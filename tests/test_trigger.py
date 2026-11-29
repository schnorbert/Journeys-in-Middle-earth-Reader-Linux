import unittest

from jime_reader.trigger import (
    EV_KEY,
    INPUT_EVENT_STRUCT,
    KEY_PRESS,
    parse_input_events,
    resolve_input_code,
)


class TestTrigger(unittest.TestCase):
    def test_resolve_named_and_numeric_codes(self) -> None:
        self.assertEqual(resolve_input_code("right_click"), 273)
        self.assertEqual(resolve_input_code("F9"), 67)
        self.assertEqual(resolve_input_code("0x111"), 273)
        self.assertEqual(resolve_input_code(275), 275)
        with self.assertRaises(ValueError):
            resolve_input_code("not_a_real_button")

    def test_parse_input_events(self) -> None:
        raw = INPUT_EVENT_STRUCT.pack(100, 500, EV_KEY, 273, KEY_PRESS) + INPUT_EVENT_STRUCT.pack(
            100, 600, EV_KEY, 67, 0
        )
        events = parse_input_events(raw)
        self.assertEqual(events, [(EV_KEY, 273, KEY_PRESS), (EV_KEY, 67, 0)])


if __name__ == "__main__":
    unittest.main()
