"""
Offline tests for the Stage 1 read tools: BODYSTRUCTURE parsing,
get_folder_status / get_unread_summary, fetch_part validation.
"""

import pytest

import server


class TestParseBodystructure:
    def test_single_text_part(self):
        raw = (
            b'("text" "plain" ("charset" "utf-8") NIL NIL "7bit" 123 45)'
        )
        parts = server.parse_bodystructure(raw)
        assert len(parts) == 1
        assert parts[0]["part"] == "1"
        assert parts[0]["type"] == "text/plain"
        assert parts[0]["size"] == 123
        assert parts[0]["charset"] == "utf-8"

    def test_multipart_mixed_with_nested_alternative(self):
        raw = (
            b'(("text" "plain" ("charset" "utf-8") NIL NIL "7bit" 100 10 NIL NIL NIL NIL)'
            b'("application" "pdf" ("name" "doc.pdf") NIL NIL "base64" 5000 50 '
            b'("attachment" ("filename" "doc.pdf")) NIL NIL) '
            b'"mixed" ("boundary" "==mix") NIL NIL NIL)'
        )
        parts = server.parse_bodystructure(raw)
        assert len(parts) == 2
        assert parts[0]["part"] == "1"
        assert parts[0]["type"] == "text/plain"
        assert parts[1]["part"] == "2"
        assert parts[1]["type"] == "application/pdf"
        assert parts[1]["size"] == 5000
        assert parts[1]["filename"] == "doc.pdf"
        assert parts[1]["disposition"] == "attachment"

    def test_empty_input_returns_empty(self):
        assert server.parse_bodystructure(b"") == []
        assert server.parse_bodystructure(b"garbage") == []

    def test_quoted_params_with_spaces(self):
        raw = b'("application" "pdf" ("name" "my file.pdf") NIL NIL "base64" 99 10 "attachment" ("attachment" ("filename" "my file.pdf")))'
        parts = server.parse_bodystructure(raw)
        assert len(parts) == 1
        assert parts[0]["filename"] == "my file.pdf"


class TestParseStatusResponse:
    def test_quoted_name_with_parens(self):
        resp = '"My (Custom) Folder" (MESSAGES 10 UNSEEN 3 RECENT 1 UIDNEXT 42 UIDVALIDITY 999)'
        parsed = server._parse_status_response(resp)
        assert parsed == {
            "messages": 10, "unseen": 3, "recent": 1,
            "uidnext": 42, "uidvalidity": 999,
        }

    def test_unquoted_atom_name(self):
        resp = 'INBOX (MESSAGES 7 UNSEEN 2)'
        parsed = server._parse_status_response(resp)
        assert parsed == {"messages": 7, "unseen": 2}

    def test_empty_and_garbage(self):
        assert server._parse_status_response("") is None
        assert server._parse_status_response("not a status line") is None

    def test_unparseable_values_kept_as_strings(self):
        resp = 'INBOX (MESSAGES abc)'
        parsed = server._parse_status_response(resp)
        assert parsed == {"messages": "abc"}


class TestFetchPartValidation:
    def test_invalid_part_number_rejected(self):
        with pytest.raises(ValueError):
            server.fetch_part("INBOX", "1", "1; DROP TABLE")
        with pytest.raises(ValueError):
            server.fetch_part("INBOX", "1", "../../etc")
        with pytest.raises(ValueError):
            server.fetch_part("INBOX", "1", "")

    def test_invalid_uid_rejected(self):
        with pytest.raises(ValueError):
            server.fetch_part("INBOX", "not-a-uid", "1")


class FakeStatusConn:
    """Minimal stub for get_folder_status / get_unread_summary."""

    def __init__(self, folders):
        # folders: list of (name, messages, unseen)
        self.folders = folders

    def status(self, name, items):
        for fname, msgs, unseen in self.folders:
            if fname == name:
                resp = f'"{fname}" (MESSAGES {msgs} UNSEEN {unseen} RECENT 0 UIDNEXT 10 UIDVALIDITY 1)'
                return "OK", [resp.encode()]
        return "OK", [b'"NOSUCH" (MESSAGES 0 UNSEEN 0)']

    def list(self):
        lines = []
        for fname, msgs, unseen in self.folders:
            flags = "\\HasNoChildren"
            lines.append(f'({flags}) NIL "{fname}"'.encode())
        return "OK", lines


class TestGetFolderStatus:
    def test_parses_quoted_name_response(self, monkeypatch):
        from test_security_fixes import make_stubbed_connection
        conn = FakeStatusConn([("INBOX", 5, 2)])
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.get_folder_status("INBOX")
        assert result["folder"] == "INBOX"
        assert result["messages"] == 5
        assert result["unseen"] == 2
        assert result["uidnext"] == 10
        assert result["uidvalidity"] == 1

    def test_invalid_folder_rejected(self):
        with pytest.raises(ValueError):
            server.get_folder_status("bad\nfolder")


class TestGetUnreadSummary:
    def test_totals_and_summary(self, monkeypatch):
        from test_security_fixes import make_stubbed_connection
        conn = FakeStatusConn([
            ("INBOX", 10, 3),
            ("Archive", 4, 1),
        ])
        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(conn))
        result = server.get_unread_summary()
        assert result["INBOX"]["messages"] == 10
        assert result["INBOX"]["unseen"] == 3
        assert result["Archive"]["unseen"] == 1
        assert result["_summary"]["total_unseen"] == 4
        assert result["_summary"]["total_messages"] == 14
        assert result["_summary"]["folders_scanned"] == 2


class TestInspectEmail:
    def test_parses_multi_section_fetch_response(self, monkeypatch):
        from test_security_fixes import make_stubbed_connection

        bs = b'("text" "plain" ("charset" "utf-8") NIL NIL "7bit" 12345 10)'
        header = b"Subject: Hello world\r\nFrom: a@b.c\r\nTo: d@e.f\r\nDate: Mon, 1 Jan 2024 10:00:00 +0000\r\n\r\n"

        class FakeInspectConn:
            def select(self, folder, readonly=False):
                return ("OK", [b"1 EXISTS"])

            def uid(self, command, uid, items):
                assert command.upper() == "FETCH"
                return ("OK", [
                    (b"1 (RFC822.SIZE 12345 BODYSTRUCTURE {" + str(len(bs)).encode() + b"}", bs),
                    (b"1 (BODY[HEADER.FIELDS (SUBJECT FROM TO DATE)] {" + str(len(header)).encode() + b"}", header),
                ])

        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(FakeInspectConn()))
        result = server.inspect_email("INBOX", "1")
        assert result["id"] == "1"
        assert result["subject"] == "Hello world"
        assert result["from"] == "a@b.c"
        assert result["to"] == "d@e.f"
        assert result["size"] == 12345
        assert len(result["parts"]) == 1
        assert result["parts"][0]["size"] == 12345
        assert result["provenance"] == "untrusted_remote"

    def test_parses_inline_bodystructure_in_header_envelope(self, monkeypatch):
        """Yandex returns BODYSTRUCTURE inline in the SAME envelope line as
        the header literal — e.g.
        "7 (UID 1 RFC822.SIZE 45736 BODYSTRUCTURE ((...)) BODY[HEADER.FIELDS (...)] {549}".
        The parts list must still be populated."""
        from test_security_fixes import make_stubbed_connection

        bs = (
            b'(("text" "plain" ("charset" "utf-8") NIL NIL "base64" 10054 131 NIL NIL NIL NIL)'
            b'("text" "html" ("charset" "utf-8") NIL NIL "base64" 31772 410 NIL NIL NIL NIL)'
            b' "alternative" ("boundary" "==mix==") NIL NIL NIL)'
        )
        header = b"Subject: Hello world\r\nFrom: a@b.c\r\nTo: d@e.f\r\nDate: Mon, 1 Jan 2024 10:00:00 +0000\r\n\r\n"

        class FakeInlineConn:
            def select(self, folder, readonly=False):
                return ("OK", [b"1 EXISTS"])

            def uid(self, command, uid, items):
                assert command.upper() == "FETCH"
                env = (
                    b"7 (UID 1 RFC822.SIZE 45736 BODYSTRUCTURE "
                    + bs
                    + b" BODY[HEADER.FIELDS (SUBJECT FROM TO DATE)] {"
                    + str(len(header)).encode()
                    + b"}"
                )
                return ("OK", [(env, header)])

        monkeypatch.setattr(server, "imap_connection", make_stubbed_connection(FakeInlineConn()))
        result = server.inspect_email("INBOX", "1")
        assert result["size"] == 45736
        assert result["subject"] == "Hello world"
        assert len(result["parts"]) == 2
        assert result["parts"][0]["type"] == "text/plain"
        assert result["parts"][1]["type"] == "text/html"
        assert result["parts"][0]["size"] == 10054
        assert result["provenance"] == "untrusted_remote"

    def test_rejects_bad_uid(self):
        with pytest.raises(ValueError):
            server.inspect_email("INBOX", "not-a-uid")
