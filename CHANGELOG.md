# Changelog

All notable changes to this project will be documented in this file.

## [0.0.3] - 2026-12-01

### Fixed
- `inspect_email` returned an empty `parts` list on live mailboxes: Yandex returns the BODYSTRUCTURE inline in the same envelope line as the header literal, and the header-literal branch took precedence over inline extraction. The inline bodystructure is now extracted unconditionally before the branch, and a test covering the live envelope layout was added. Verified live (INBOX 16565): `[text/plain 10054, text/html 31772]`.

## [0.0.2] - 2026-12-01

### Changed
- Migrate to MCP Python SDK 2: `FastMCP` (from `mcp.server.fastmcp`, removed in 2.x) replaced with `MCPServer` from `mcp.server.mcpserver`; server is now constructed with `version=VERSION` so initialize reports this package's version. Tool decorators (`@mcp.tool()`) and the stdio `mcp.run(transport="stdio")` entrypoint are unchanged.
- Require `mcp>=2,<3`.

### Added
- Stage 1 read tools (ported from upstream PR #1): `parse_bodystructure` / `inspect_email` / `fetch_part` / `get_folder_status` / `get_unread_summary`. `inspect_email` returns headers + MIME structure + size without downloading bodies; `fetch_part` fetches a single MIME part by part number; `get_folder_status`/`get_unread_summary` report counts via IMAP STATUS.
- Stage 2 bulk tools: `bulk_set_flags` (+ `bulk_mark_read`/`bulk_mark_unread`/`bulk_mark_flagged`), `bulk_move`, `bulk_delete`. ~500-UID chunking, UID validation, atomic UID MOVE when supported (COPY + scoped EXPUNGE fallback), Trash discovery via RFC6154 `\Trash` (never a hardcoded localized name).
- Stage 3 extended search: atom-arg keywords (SINCE/BEFORE/ON, SENTSINCE/SENTBEFORE/SENTON, LARGER/SMALLER, KEYWORD/UNKEYWORD, UID), `HEADER <field> <value>`, and `offset` pagination in `search_emails`.
- `send_email` gains `save_copy` (default True): appends a copy into the `\Sent` folder (discovered via RFC6154), non-fatal on failure (the email is already sent). `SendResult` now carries `sent_copy` (None on skip/failure).

## [0.0.1] - 2025-12-22

### Added
- Initial release of Yandex Mail MCP Server
- List folders with decoded Russian names (IMAP UTF-7)
- Search emails with IMAP queries (FROM, SUBJECT, UNSEEN, etc.)
- Cyrillic/UTF-8 search support
- Read email content (text/HTML body)
- Download attachments to disk
- Send emails (plain text or HTML)
- Move emails between folders
- Delete emails (move to Trash)
- Behavioral tests with pytest

### Documentation
- README with installation and usage instructions
- Claude Desktop setup guide (CLAUDE_DESKTOP.md)
- Example environment configuration (.env.example)
