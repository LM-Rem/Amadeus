import unittest
from unittest.mock import Mock
from deploy.product170.qq_voice_compat import media_compatible_request

class Compatibility(unittest.TestCase):
    def test_media_has_placeholder_only_and_logs_no_identity_or_body(self):
        wire=Mock(return_value=(400,{}, {"code":40011000,"message":"private body"}))
        logs=[];send=media_compatible_request(wire,logs.append)
        payload={"msg_type":7,"media":{"file_info":"private-info"},"msg_id":"secret-id","msg_seq":2}
        send("POST","/v2/users/private-owner/messages",{"Authorization":"secret-token"},payload)
        self.assertEqual(wire.call_args.args[3],dict(payload,content=" "))
        self.assertNotIn("content",payload)
        self.assertEqual(logs,["Amadeus QQ media send HTTP 400 biz 40011000"])
    def test_text_unchanged_no_logging(self):
        wire=Mock(return_value=(200,{},{}));logs=[];send=media_compatible_request(wire,logs.append)
        payload={"msg_type":0,"content":"private"};send("POST","/v2/users/private-owner/messages",{},payload)
        self.assertIs(wire.call_args.args[3],payload); self.assertEqual(logs,[])
    def test_does_not_retry_failed_upload(self):
        wire=Mock(side_effect=OSError("private"));logs=[];send=media_compatible_request(wire,logs.append)
        with self.assertRaises(OSError):send("POST","/v2/users/private-owner/files",{}, {"srv_send_msg":False,"file_data":"private"})
        self.assertEqual(wire.call_count,1); self.assertEqual(logs,["Amadeus QQ media upload transport_error OSError"])
