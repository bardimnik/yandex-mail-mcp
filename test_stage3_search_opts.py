"""
Offline tests for stage 3 extended search: atom-arg keywords, HEADER, offset.
"""

import pytest

import server
from test_security_fixes import make_stubbed_connection


class TestAtomArgKeywords:
    def test_since_and_before_unquoted(self):
        assert server.build_imap_search_criteria("SINCE 01-Dec-2024") == [
            "SINCE", "01-Dec-2024"]
        assert server.build_imap_search_criteria("BEFORE 31-Dec-2024") == [
            "BEFORE", "31-Dec-2024"]

    def test_sentsince_sentbefore_senton(self):
        assert server.build_imap_search_criteria("SENTSINCE 01-Dec-2024") == [
            "SENTSINCE", "01-Dec-2024"]
        assert server.build_imap_search_criteria("SENTBEFORE 31-Dec-2024") == [
            "SENTBEFORE", "31-Dec-2024"]
        assert server.build_imap_search_criteria("SENTON 15-Dec-2024") == [
            "SENTON", "15-Dec-2024"]

    def test_larger_smaller(self):
        assert server.build_imap_search_criteria("LARGER 10000") == ["LARGER", "10000"]
        assert server.build_imap_search_criteria("SMALLER 500") == ["SMALLER", "500"]

    def test_keyword_unkeyword(self):
        assert server.build_imap_search_criteria("KEYWORD important") == [
            "KEYWORD", "important"]
        assert server.build_imap_search_criteria("UNKEYWORD junk") == [
            "UNKEYWORD", "junk"]

    def test_uid(self):
        assert server.build_imap_search_criteria("UID 42") == ["UID", "42"]

    def test_atom_value_rejects_whitespace(self):
        with pytest.raises(ValueError):
            server.build_imap_search_criteria('KEYWORD "my flag"')

    def test_atom_value_strips_wrapping_quotes(self):
        # Quoted atom is normalized to bare form
        assert server.build_imap_search_criteria('SINCE "01-Dec-2024"') == [
            "SINCE", "01-Dec-2024"]

    def test_atom_value_rejects_braces(self):
        with pytest.raises(ValueError):
            server.build_imap_search_criteria("SINCE {2}")

    def test_missing_value_rejected(self):
        with pytest.raises(ValueError, match="Missing value"):
            server.build_imap_search_criteria("LARGER")
        with pytest.raises(ValueError, match="Missing value"):
            server.build_imap_search_criteria("UID")


class TestHeaderKeyword:
    def test_simple_header(self):
        assert server.build_imap_search_criteria('HEADER List-Id "<announce.example>"') == [
            "HEADER", "List-Id", '"<announce.example>"']

    def test_multi_word_value(self):
        assert server.build_imap_search_criteria('HEADER X-Custom "multi word value"') == [
            "HEADER", "X-Custom", '"multi word value"']

    def test_missing_value_rejected(self):
        with pytest.raises(ValueError):
            server.build_imap_search_criteria("HEADER X-Custom")

    def test_invalid_field_rejected(self):
        with pytest.raises(ValueError):
            server.build_imap_search_criteria('HEADER "bad field" "value"')


class FakeSearchConn:
    """Stub returning a known set of UIDs and a few header payloads."""

    def __init__(self, uids):
        self.uids = list(uids)

    def select(self, folder, readonly=False):
        return ("OK", [b"1 EXISTS"])

    def uid(self, command, *args):
        cmd = command.upper()
        if cmd == "SEARCH":
            return ("OK", [" ".join(self.uids).encode()])
        if cmd == "FETCH":
            uid_arg = args[0]
            return ("OK", [(None, b"Subject: s\r\nFrom: a@b\r\nDate: Mon, 1 Jan 2024\r\n\r\n")])
        raise AssertionError(f"unexpected uid command: {cmd}")


class TestOffsetPagination:
    def test_offset_skips_newest_first(self, monkeypatch):
        conn = FakeSearchConn(["1", "2", "3", "4", "5"])
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.search_emails("INBOX", "ALL", limit=2, offset=1)
        # newest first: 5,4,3,2,1 -> skip 1 -> 4,3
        assert [e["id"] for e in result] == ["4", "3"]

    def test_offset_zero_unchanged(self, monkeypatch):
        conn = FakeSearchConn(["1", "2", "3"])
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.search_emails("INBOX", "ALL", limit=2)
        assert [e["id"] for e in result] == ["3", "2"]

    def test_offset_beyond_end_returns_empty(self, monkeypatch):
        conn = FakeSearchConn(["1", "2"])
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.search_emails("INBOX", "ALL", limit=2, offset=10)
        assert result == []
