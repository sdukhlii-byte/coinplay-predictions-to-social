from textlen import x_len
import x_api


def test_plain_ascii_and_cyrillic():
    assert x_len("hello") == 5
    assert x_len("привет") == 6


def test_emoji_counts_double():
    assert x_len("🤖") == 2
    assert x_len("🤖 AI") == 5
    assert x_len("❤️") == 2  # U+2764 весит 2, вариационный селектор не считается


def test_urls_and_bare_domains_are_23():
    assert x_len("https://example.com/very/long/path?x=1") == 23
    assert x_len("Play on coinplay.com now") == len("Play on ") + 23 + len(" now")


def test_fit_respects_weighted_length():
    blocks = ["🤖 COINPLAY AI PREDICTIONS"] + [f"🔹 Model {i}: Team A ✅ [12/20 · 60%]" for i in range(12)]
    text = "\n\n".join(blocks + ["🎮 Play on coinplay.com"])
    out = x_api.fit(text, 250)
    assert x_len(out) <= 250
    assert out.endswith("🎮 Play on coinplay.com")
