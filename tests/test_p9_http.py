import http.client
import json
import unittest

from amadeus.p9_lab import MAX_BODY, PREFIX, running_lab


class P9HTTPTest(unittest.TestCase):
    def test_transport_only_loopback_credential_and_strict_body(self):
        with running_lab() as lab:
            bearer = {"Authorization":"Bearer "+lab.tokens["desktop-fixture"]}
            def request(method, route, body=None, headers=None):
                conn=http.client.HTTPConnection("127.0.0.1",lab.port,timeout=3)
                try:
                    conn.request(method,PREFIX+route,body,headers or {})
                    response=conn.getresponse()
                    self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
                    self.assertIsNone(response.getheader("Set-Cookie"))
                    return response.status,json.loads(response.read())
                finally:
                    conn.close()
            self.assertEqual(request("GET","/health"),(200,{"epoch":lab.epoch,"mode":"synthetic-loopback"}))
            self.assertEqual(request("GET","/health",headers={"Host":"example.invalid"})[0],403)
            self.assertEqual(request("GET","/health",headers={"Origin":"http://127.0.0.1"})[0],403)
            self.assertEqual(request("OPTIONS","/health",headers={"Sec-Fetch-Site":"same-origin"})[0],403)
            self.assertEqual(request("GET","/unknown",headers=bearer)[0],404)
            self.assertEqual(request("GET","/events",headers=bearer)[0],405)
            self.assertEqual(request("GET","/sync")[0],401)
            self.assertEqual(request("GET","/sync",headers={"Authorization":"Bearer invalid"})[0],401)
            self.assertEqual(request("GET","/sync?epoch=x&after=0&after=1&limit=1",headers=bearer)[0],400)
            headers={**bearer,"Content-Type":"application/json"}
            self.assertEqual(request("POST","/events",b'{"event_id":1,"event_id":2}',headers)[0],400)
            # Keep full POSTs on one connection each: sending just the
            # headers does not exercise closing with a queued body.
            for path, body, sent_headers, status, code in (
                ("/events", b" " * (MAX_BODY + 1), headers, 413, "body_too_large"),
                ("/pair/claim", b"{}", headers, 404, "path_unknown"),
                ("/events", b"{}", bearer, 415, "json_required"),
            ):
                with self.subTest(path=path, status=status):
                    self.assertEqual(request("POST", path, body, sent_headers),
                                     (status, {"error": code}))

    def test_header_only_rejections_finish_before_any_body_is_sent(self):
        # Both failures in the Windows logs occurred before the client saw a
        # status line.  Check the documented replies without a racing body,
        # in addition to (not instead of) the original complete POST tests.
        with running_lab() as lab:
            for path, length, status, code in (
                ("/events", MAX_BODY + 1, 413, "body_too_large"),
                ("/pair/claim", 2, 404, "path_unknown"),
            ):
                with self.subTest(path=path):
                    conn = http.client.HTTPConnection("127.0.0.1", lab.port, timeout=3)
                    try:
                        conn.putrequest("POST", PREFIX + path)
                        conn.putheader("Authorization", "Bearer " + lab.tokens["desktop-fixture"])
                        conn.putheader("Content-Type", "application/json")
                        conn.putheader("Content-Length", str(length))
                        conn.endheaders()  # Do not send or half-close the body.
                        response = conn.getresponse()
                        self.assertEqual(response.status, status)
                        self.assertEqual(response.getheader("Connection"), "close")
                        self.assertEqual(json.loads(response.read()), {"error": code})
                    finally:
                        conn.close()

    def test_restart_only_returns_fresh_synthetic_epoch_and_credentials(self):
        with running_lab() as first:
            tokens, epoch = first.tokens, first.epoch
            self.assertEqual(len(set(tokens.values())),2)
        with running_lab() as second:
            self.assertNotEqual(second.epoch,epoch)
            self.assertTrue(set(tokens.values()).isdisjoint(second.tokens.values()))

