import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from app.runtime import configure


class RuntimeTests(unittest.TestCase):
    def test_required_settings(self):
        env = dict(RAG_ENV="production",LOCAL_RAG="true",GROQ_API_KEY="fixture",
                   RAG_PG_PASSWORD="fixture",RAG_REDIS_PASSWORD="fixture")
        self.assertTrue(configure(env))
        for key in set(env) - {"RAG_ENV"}:
            with self.assertRaises(RuntimeError):
                configure({name:value for name,value in env.items() if name != key})
        with self.assertRaises(RuntimeError):
            configure({"RAG_ENV":"prodution"})

    def test_mounted_secret(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "key"
            env = {"GROQ_API_KEY_FILE":str(path)}
            with self.assertRaises(RuntimeError):
                configure(env)
            path.write_text("fixture\n", encoding="utf8")
            self.assertFalse(configure(env))
            self.assertEqual(env["GROQ_API_KEY"],"fixture")
            with self.assertRaises(RuntimeError):
                configure(env)
