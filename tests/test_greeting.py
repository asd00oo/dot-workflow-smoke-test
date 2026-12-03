import unittest

from greeting import hello


class GreetingTests(unittest.TestCase):
    def test_hello(self):
        self.assertEqual(hello("Dot"), "Hello, Dot!")

    def test_name_is_trimmed(self):
        self.assertEqual(hello("  Dot  "), "Hello, Dot!")

    def test_blank_name_defaults_to_world(self):
        self.assertEqual(hello("  "), "Hello, World!")


if __name__ == "__main__":
    unittest.main()
