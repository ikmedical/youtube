from pc_clip.browser import limit_hashtags


def test_limit_hashtags_keeps_first_five_and_urls():
    text = "t\n\nhttp://a.b/#x\n#a #b #c #d #e #f #g"
    assert limit_hashtags(text) == "t\n\nhttp://a.b/#x\n#a #b #c #d #e"


def test_limit_hashtags_counts_title_tags():
    assert limit_hashtags("제목 #1 #2\n\n#3 #4 #5 #6") == "제목 #1 #2\n\n#3 #4 #5"
