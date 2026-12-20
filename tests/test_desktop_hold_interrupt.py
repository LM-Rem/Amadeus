import unittest
from unittest.mock import Mock, patch

from amadeus.desktop import primary_pointer_held, space_held


class PointerHoldTest(unittest.TestCase):
    def test_checks_current_primary_button_including_swapped_mapping(self):
        user = Mock()
        with patch("amadeus.desktop.pointer_api",return_value=user):
            user.GetSystemMetrics.return_value = 0
            user.GetAsyncKeyState.return_value = -32768
            self.assertTrue(primary_pointer_held())
            user.GetAsyncKeyState.assert_called_once_with(0x01)
            user.GetSystemMetrics.assert_called_once_with(23)
            user.GetSystemMetrics.return_value = 1
            user.GetAsyncKeyState.return_value = 1  # old press bit only
            self.assertFalse(primary_pointer_held())
            user.GetAsyncKeyState.assert_called_with(0x02)
            user.GetAsyncKeyState.return_value = 0
            self.assertFalse(primary_pointer_held())

    def test_space_also_ignores_the_stale_press_bit(self):
        user = Mock()
        with patch("amadeus.desktop.pointer_api",return_value=user):
            user.GetAsyncKeyState.return_value = 1
            self.assertFalse(space_held())
            user.GetAsyncKeyState.return_value = -32767
            self.assertTrue(space_held())
            user.GetAsyncKeyState.assert_called_with(0x20)
