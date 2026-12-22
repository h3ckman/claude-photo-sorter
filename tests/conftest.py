"""Tests import the scripts directly, the way the scripts import each other."""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

# Never read the person's real .env (it holds their keys): every test sees an empty one unless it sets its own.
import common  # noqa: E402

common.ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no-such.env")
common.dotenv.__defaults__ = (common.ENV_FILE,)
