# kobalt-mail

Lokale MCP-server voor de Kobalt-mailbox (Strato IMAP). Leest mail, zet concepten in Drafts als HTML en verplaatst berichten tussen mappen. Versturen en verwijderen zitten er bewust niet in.

## Bestanden
- `mcp_server.py`: de MCP-server (stdio, alleen standaardbibliotheek). Wordt gestart door de Claude desktop-app.
- `imap_test.py`: IMAP-verbinding en hulpfuncties, en een losse test zonder MCP.

## Tools
- `list_folders`, `list_messages`, `read_message`, `create_draft` (HTML), `move_message`

## Wachtwoord
Het wachtwoord staat in de Windows Credential Manager, niet in code of config:

    python -m keyring set kobalt-mail <kobalt-adres>

Installeer `keyring` met hetzelfde Python als in de MCP-config.

## Omgeving
- `KOBALT_MAIL_USER`: het volledige Kobalt-adres
- `KOBALT_IMAP_HOST` (standaard `imap.strato.de`), `KOBALT_IMAP_PORT` (standaard `993`)

Logs staan in `%LOCALAPPDATA%\kobalt-mail\logs`.
