from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from amadeus.motion import Output, open_output_stream, same_default_wasapi


class AudioError(Exception):
    pass


class RouteTest(unittest.TestCase):
    def device(self):
        def endpoint(index, api, label="Speakers"):
            return {"index": index, "hostapi": api, "name": label, "max_output_channels": 2}
        devices = [endpoint(0, 0), endpoint(1, 0, "Headphones"), endpoint(2, 1), endpoint(3, 1, "HDMI")]
        hosts = [{"name": "MME", "default_output_device": 0},
                 {"name": "Windows WASAPI", "default_output_device": 2}]
        check = Mock()
        driver = SimpleNamespace(query_hostapis=lambda:hosts,
                                 query_devices=lambda **kw:devices[0] if kw else devices,
                                 check_output_settings=check, PortAudioError=AudioError,
                                 WasapiSettings=Mock(return_value="shared"))
        return driver, devices, hosts

    def test_exact_endpoint_and_format(self):
        driver, _, _ = self.device()
        self.assertEqual(same_default_wasapi(driver,44100),(2,"shared"))
        driver.WasapiSettings.assert_called_once_with(auto_convert=True)
        driver.check_output_settings.assert_called_once_with(device=2,channels=1,dtype="float32",
                                                             samplerate=44100,extra_settings="shared")
        driver.check_output_settings.side_effect = AudioError()
        self.assertIsNone(same_default_wasapi(driver,44100))

    def test_no_guess_when_name_not_unique_or_defaults_disagree(self):
        driver, devices, hosts = self.device()
        devices[3]["name"] = "Speakers"
        self.assertIsNone(same_default_wasapi(driver,44100))
        devices[3]["name"] = "HDMI"
        hosts[1]["default_output_device"] = 3
        self.assertIsNone(same_default_wasapi(driver,44100))
        hosts[1]["default_output_device"] = 2
        devices[1]["name"] = "Speakers"
        self.assertIsNone(same_default_wasapi(driver,44100))
        devices[1]["name"] = "Headphones"
        hosts[0]["default_output_device"] = 1
        self.assertIsNone(same_default_wasapi(driver,44100))
        driver.check_output_settings.assert_not_called()

    def test_fallback_only_if_fast_device_open_fails(self):
        driver, _, _ = self.device()
        driver.OutputStream = Mock(side_effect=[AudioError(), "default"])
        self.assertEqual(open_output_stream(driver,(2,"shared"),samplerate=44100), "default")
        self.assertEqual([call.kwargs for call in driver.OutputStream.call_args_list],
                         [{"device":2,"extra_settings":"shared","samplerate":44100},{"samplerate":44100}])

    def test_cancelled_turn_never_opens_device(self):
        driver, _, _ = self.device()
        driver.OutputStream = Mock()
        output = Output(Mock(), driver, prefer_wasapi=True)
        ticket = Event()
        ticket.set()
        with patch("amadeus.motion.same_default_wasapi") as select:
            output([.2],44100,ticket)
        select.assert_not_called()
        driver.OutputStream.assert_not_called()



class ASRPrimeTest(unittest.TestCase):
    def test_at_most_one_load_without_opening_an_input_stream(self):
        from amadeus.capture import DecoderWarmup
        decoder = object()
        factory = Mock(return_value=decoder)
        cache = DecoderWarmup(factory)
        factory.assert_not_called()
        cache.start()
        cache.start()
        self.assertTrue(cache.ready.wait(1))
        self.assertIs(cache.take(Event()),decoder)
        cache.start()
        factory.assert_called_once_with()

    def test_cancelled_wait_returns_before_loader_and_can_handoff_to_next_request(self):
        from amadeus.capture import DecoderWarmup
        gate, stop = Event(), Event()
        item = object()
        def slow():
            gate.wait(3)
            return item
        cache = DecoderWarmup(slow)
        cache.start()
        stop.set()
        try:
            self.assertIsNone(cache.take(stop))
            self.assertFalse(cache.ready.is_set())
        finally:
            gate.set()
        self.assertIs(cache.take(Event()),item)

    def test_thread_creation_failure_does_not_leave_a_pending_load(self):
        from amadeus.capture import DecoderWarmup
        factory = Mock()
        cache = DecoderWarmup(factory)
        with patch("amadeus.capture.Thread") as thread:
            thread.return_value.start.side_effect = RuntimeError("synthetic")
            cache.start()
        self.assertIsNone(cache.take(Event()))
        factory.assert_not_called()

    def test_no_prime_when_gesture_never_started_and_error_allows_fallback(self):
        from amadeus.capture import DecoderWarmup
        factory = Mock(side_effect=OSError("synthetic"))
        cache = DecoderWarmup(factory)
        self.assertIsNone(cache.take(Event()))
        cache.start()
        factory.assert_not_called()
        cache = DecoderWarmup(factory)
        cache.start()
        self.assertIsNone(cache.take(Event()))
        factory.assert_called_once_with()
