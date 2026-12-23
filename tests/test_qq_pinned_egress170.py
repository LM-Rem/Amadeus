import unittest
from unittest.mock import Mock,patch
from deploy.product170 import qq_pinned_egress as pinned

PINS={"api.bot.qq.com":["14.18.251.49","14.29.103.120"],"api.sgroup.qq.com":["119.147.3.206"]}

class PinnedEgressTests(unittest.TestCase):
    def test_strict_pins(self):
        for bad in ({},dict(PINS,**{"fake.qq.com":["1.1.1.1"]}),dict(PINS,**{"api.bot.qq.com":["127.0.0.1"]})):
            with self.assertRaises(ValueError):pinned.make_pinned_transport(bad)

    def test_ws_denial_before_socket(self):
        _,ws=pinned.make_pinned_transport(PINS)
        with patch.object(pinned.socket,"socket") as dial:
            for bad in ("ws://api.bot.qq.com","wss://example.com","wss://api.bot.qq.com:8443","wss://user@api.bot.qq.com","wss://api.bot.qq.com#fragment"):
                with self.assertRaises(ValueError):ws(bad)
            dial.assert_not_called()

    def test_fixed_tls_and_no_http_retry_after_send(self):
        req,_=pinned.make_pinned_transport(PINS)
        first,second,tls=Mock(),Mock(),Mock()
        first.connect.side_effect=OSError("synthetic connect failure")
        tls.sendall.side_effect=OSError("synthetic write failure")
        context=Mock();context.wrap_socket.return_value=tls
        with patch.object(pinned.socket,"socket",side_effect=[first,second]) as dial, patch.object(pinned.socket,"getaddrinfo",side_effect=AssertionError("DNS forbidden")), patch.object(pinned.ssl,"create_default_context",return_value=context):
            with self.assertRaises(OSError):req("POST","/app/getAppAccessToken",{}, {"synthetic":True})
            self.assertEqual(dial.call_count,2)
            first.connect.assert_called_once_with(("14.18.251.49",443))
            first.close.assert_called_once()
            second.connect.assert_called_once_with(("14.29.103.120",443))
            context.wrap_socket.assert_called_once_with(second,server_hostname="api.bot.qq.com")
            tls.sendall.assert_called_once()

if __name__=="__main__":unittest.main()
