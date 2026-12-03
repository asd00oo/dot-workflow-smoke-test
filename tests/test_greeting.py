import unittest

from greeting import hello


class GreetingTests(unittest.TestCase):
    def test_hello(self):
        self.assertEqual(hello("Dot"), "Hello, Dot!")


if __name__ == "__main__":
    unittest.main()
