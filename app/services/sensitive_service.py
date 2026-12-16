"""敏感词校验（SRS 6.1 / 附录 A）。

两级词库：
  level=block  —— 直接拦截，不允许提交；
  level=review —— 允许发布，但内容转人工审核（由内容发布流程处理）。

总开关在系统设置 sensitive_filter_enabled（默认开启）。
"""

from __future__ import annotations

from app.extensions import db
from app.models import SensitiveWord
from app.utils.errors import ValidationError
from app.utils.settings import get_bool_setting


def enabled_words() -> list[SensitiveWord]:
    """启用的敏感词，按词长倒序——先匹配长词，避免“代写”被“写”抢先命中。"""
    if not get_bool_setting("sensitive_filter_enabled", True):
        return []
    words = db.session.query(SensitiveWord).filter(SensitiveWord.is_enabled == 1).all()
    return sorted(words, key=lambda w: len(w.word), reverse=True)


def find_hits(text: str) -> list[str]:
    """找出文本里命中的敏感词。"""
    if not text:
        return []
    content = text.lower()
    hits: list[str] = []
    for word in enabled_words():
        if word.word.lower() in content:
            hits.append(word.word)
    return hits


def has_blocking_word(text: str) -> bool:
    """是否命中 block 级敏感词。"""
    if not text:
        return False
    content = text.lower()
    return any(
        word.level == "block" and word.word.lower() in content
        for word in enabled_words()
    )


def has_review_word(text: str) -> bool:
    """是否命中 review 级敏感词（转人工审核）。"""
    if not text:
        return False
    content = text.lower()
    return any(
        word.level == "review" and word.word.lower() in content
        for word in enabled_words()
    )


def assert_clean(text: str, field: str = "内容") -> None:
    """严格模式：命中任何敏感词都拒绝提交。

    用于昵称、学号这类短字段——它们命中任何词都该让用户改。
    """
    hits = find_hits(text)
    if hits:
        raise ValidationError(f"{field}包含不允许使用的词：{'、'.join(hits[:3])}")


def classify(text: str) -> tuple[bool, list[str]]:
    """宽松模式：返回 (是否需要转人工审核, 命中词列表)。

    用于服务/商品/任务的标题与描述——block 级直接拦，review 级转审核。
    """
    hits = find_hits(text)
    if not hits:
        return False, []
    if has_blocking_word(text):
        raise ValidationError(f"内容包含不允许发布的词：{'、'.join(hits[:3])}")
    return has_review_word(text), hits
