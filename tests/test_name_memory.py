import unittest

from app.agents.name_memory import declared_name, is_name_request, name_reply


def user(text):
    return {"role": "user", "content": text}


class NameMemoryTests(unittest.TestCase):
    def test_legacy_conversation(self):
        messages = [
            user("My name is siddu , please remember me"),
            {"role": "assistant", "content": "Nice to meet you!"},
            user("what is my name?"),
        ]
        self.assertTrue(is_name_request(messages[0]["content"]))
        self.assertEqual(name_reply(messages), ("Your name is Siddu.", "Siddu"))

    def test_checkpoint_and_correction(self):
        self.assertEqual(name_reply([user("What's my name again?")], "Siddu")[1], "Siddu")
        self.assertEqual(name_reply([user("Please call me Sam")], "Siddu")[1], "Sam")
        self.assertEqual(declared_name("Hi, my name is Siddu and please remember me."), "Siddu")
        self.assertEqual(declared_name("My name is Mary-Jane. Please remember my name."), "Mary-Jane")

    def test_no_name_from_assistant_or_document_question(self):
        messages = [{"role": "assistant", "content": "My name is Sam"}, user("What is my name?")]
        self.assertIsNone(name_reply(messages)[1])
        self.assertFalse(is_name_request("What is my namespace?"))
        self.assertFalse(is_name_request("My name is Siddu and explain Kubernetes."))
