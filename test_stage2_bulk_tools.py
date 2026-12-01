"""
Offline tests for stage 2 bulk tools: bulk_set_flags, bulk_mark_*,
bulk_move, bulk_delete.
"""

import pytest

import server
from test_security_fixes import make_stubbed_connection


class FakeBulkConn:
    """Minimal stub for bulk tools."""

    def __init__(self, capabilities=("UIDPLUS", "MOVE"), deleted_ids=None,
                 trash_line=b'(\\HasNoChildren \\Trash) NIL "Trash"',
                 move_status="OK"):
        self.capabilities = tuple(capabilities)
        self.deleted_ids = list(deleted_ids or [])
        self.trash_line = trash_line
        self.move_status = move_status
        self.stores = []
        self.expunged = False
        self.uid_expunged = []
        self.moves = []
        self.copies = []

    def select(self, folder, readonly=False):
        return ("OK", [b"1 EXISTS"])

    def list(self):
        return ("OK", [self.trash_line])

    def expunge(self):
        self.expunged = True
        return ("OK", [b"1"])

    def uid(self, command, *args):
        cmd = command.upper()
        if cmd == "SEARCH":
            criteria = args[1:] if args and args[0] == "CHARSET" else args
            assert criteria == ("DELETED",), f"unexpected search: {criteria}"
            return ("OK", [" ".join(self.deleted_ids).encode()])
        if cmd == "STORE":
            self.stores.append((args[0], args[1], args[2]))
            return ("OK", None)
        if cmd == "MOVE":
            self.moves.append((args[0], args[1]))
            return (self.move_status, None)
        if cmd == "COPY":
            self.copies.append((args[0], args[1]))
            return ("OK", None)
        if cmd == "EXPUNGE":
            self.uid_expunged.append(args[0])
            return ("OK", None)
        raise AssertionError(f"unexpected uid command: {cmd}")


class TestNormalizeUidList:
    def test_rejects_empty(self):
        with pytest.raises(ValueError):
            server._normalize_uid_list([])

    def test_rejects_non_numeric(self):
        with pytest.raises(ValueError):
            server._normalize_uid_list(["abc"])

    def test_rejects_zero(self):
        with pytest.raises(ValueError):
            server._normalize_uid_list(["0"])

    def test_normalizes_strings(self):
        assert server._normalize_uid_list(["1", " 2 "]) == ["1", "2"]


class TestBulkSetFlags:
    def test_rejects_bad_flags(self):
        with pytest.raises(ValueError):
            server.bulk_set_flags("INBOX", ["1"], add=["Seen extra"])
        with pytest.raises(ValueError):
            server.bulk_set_flags("INBOX", ["1"], add=["Seen)"])

    def test_requires_add_or_remove(self):
        with pytest.raises(ValueError):
            server.bulk_set_flags("INBOX", ["1"])

    def test_add_and_remove(self, monkeypatch):
        conn = FakeBulkConn()
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.bulk_set_flags("INBOX", ["1", "2", "3"],
                                       add=["\\Seen"], remove=["\\Flagged"])
        assert result["status"] == "ok"
        assert result["count"] == 3
        assert result["added"] == ["\\Seen"]
        assert result["removed"] == ["\\Flagged"]
        # add then remove per chunk
        assert conn.stores[0][1] == "+FLAGS"
        assert conn.stores[1][1] == "-FLAGS"

    def test_chunking(self, monkeypatch):
        # 3 UIDs, chunk size small -> verify each chunk stores
        monkeypatch.setattr(server, "_BULK_UID_CHUNK", 2)
        conn = FakeBulkConn()
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        uids = [str(i) for i in range(1, 7)]  # 6 uids -> 3 chunks
        server.bulk_set_flags("INBOX", uids, add=["\\Seen"])
        assert len(conn.stores) == 3

    def test_mark_read_and_unread(self, monkeypatch):
        conn = FakeBulkConn()
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        r = server.bulk_mark_read("INBOX", ["1"])
        assert r["added"] == ["\\Seen"]
        r = server.bulk_mark_unread("INBOX", ["1"])
        assert r["removed"] == ["\\Seen"]
        r = server.bulk_mark_flagged("INBOX", ["1"], flagged=True)
        assert r["added"] == ["\\Flagged"]
        r = server.bulk_mark_flagged("INBOX", ["1"], flagged=False)
        assert r["removed"] == ["\\Flagged"]


class TestBulkMove:
    def test_uses_atomic_move_when_supported(self, monkeypatch):
        conn = FakeBulkConn(capabilities=("MOVE",))
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.bulk_move("INBOX", ["1", "2"], "Archive")
        assert result["status"] == "moved"
        assert result["method"] == "MOVE"
        assert result["count"] == 2
        assert conn.moves == [("1,2", "Archive")]

    def test_fallback_copy_store_expunge_with_uidplus(self, monkeypatch):
        conn = FakeBulkConn(capabilities=("UIDPLUS",))
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.bulk_move("INBOX", ["1", "2"], "Archive")
        assert result["status"] == "moved"
        assert result["method"] == "COPY+STORE+EXPUNGE"
        assert conn.uid_expunged == ["1", "2"]

    def test_fallback_skips_expunge_when_other_pending(self, monkeypatch):
        # No UIDPLUS; other message 99 pending deletion -> do not sweep it
        conn = FakeBulkConn(capabilities=(), deleted_ids=["1", "2", "99"])
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.bulk_move("INBOX", ["1", "2"], "Archive")
        assert result["status"] == "moved_copy_created_flag_not_expunged"
        assert conn.expunged is False

    def test_validates_destination(self):
        with pytest.raises(ValueError):
            server.bulk_move("INBOX", ["1"], "bad\ndest")


class TestBulkDelete:
    def test_move_to_trash_uses_move_when_supported(self, monkeypatch):
        conn = FakeBulkConn(capabilities=("MOVE",))
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.bulk_delete("INBOX", ["1", "2"])
        assert result["status"] == "moved_to_trash"
        assert result["trash_folder"] == "Trash"
        assert result["count"] == 2

    def test_permanent_delete_flags_and_expunges(self, monkeypatch):
        conn = FakeBulkConn(capabilities=("UIDPLUS",))
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.bulk_delete("INBOX", ["1", "2"], permanent=True)
        assert result["status"] == "deleted_permanently"
        assert conn.uid_expunged == ["1", "2"]

    def test_delete_from_trash_is_permanent(self, monkeypatch):
        conn = FakeBulkConn(capabilities=("UIDPLUS",))
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.bulk_delete("Trash", ["1"])
        assert result["status"] == "deleted_permanently"

    def test_missing_trash_fails_safe(self, monkeypatch):
        conn = FakeBulkConn(trash_line=b'(\\HasNoChildren) NIL "NoTrash"')
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        with pytest.raises(Exception):
            server.bulk_delete("INBOX", ["1"])
