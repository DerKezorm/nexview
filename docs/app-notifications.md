# Notifications on the iPhone and iPad app

Apple takes a notification only from the maker of the app. nexview therefore sends it through a small relay
(`https://push.nexapps.dev`), sealed for one device: the relay and Apple see neither the title nor the text.

The calls below are part of the app surface `/api/app/1`: fields may be added, none will be renamed or removed. They
need an API key, as every call of the app does. A child account gets `403 not_for_children`; its notifications go to
the parent. A read-only key can look, but not change anything (`403 apikey_read_only`).

## Can this server do it?

`GET /api/app/1/me` carries `push`: `true` when it can, `false` when the operator switched it off
(`NEXVIEW_PUSH_RELAY` is empty). A server that is too old has no such field.

## Calls

`{device}` is a random id the app makes for itself, 16 to 64 characters of `A-Za-z0-9-`. It is not the API key: an
iPhone and an iPad can share one key through iCloud, and each chooses for itself.

| Call | Body | Answer |
|---|---|---|
| `GET /api/app/1/push/{device}?language=de` | | `200` state. For a device nobody knows: `on: false` and the defaults |
| `PUT /api/app/1/push/{device}` | `{ticket, key, language, name}` | `200` state. Sign on, and renew at every start; an earlier choice stays |
| `PUT /api/app/1/push/{device}/kinds` | `{"kinds": {"watch": false}}` | `200` state. Only what is named changes |
| `POST /api/app/1/push/{device}/test` | | `204` when the relay took it |
| `DELETE /api/app/1/push/{device}` | | `204`, also for a device nobody knows |

| Error | When |
|---|---|
| `422 push_ticket_invalid` | `ticket` is empty or longer than 2000 characters, or `key` is not a usable X25519 key (base64 of 32 bytes) |
| `403 push_braucht_schluessel` | signing on without an API key |
| `404 push_device_unknown` | choosing or testing on a device that is not signed on, also when the relay just answered the test with `410` |
| `422 push_kind_unknown` | one of the kinds does not exist or is not for this account; nothing changes |
| `502 push_relay_failed` | the relay did not take the test |

State:

```json
{
  "on": true,
  "groups": [
    {
      "id": "requests",
      "title": "Requests and titles",
      "kinds": [
        {
          "id": "download_complete",
          "title": "Title has finished downloading",
          "hint": "As soon as a film or series you requested is in the library.",
          "on": true
        }
      ]
    }
  ]
}
```

Titles and hints come from the server, in German for `de` and in English for anything else, so a new kind needs no new
app. Show the groups in the order given.

## Rules

- A device belongs to the account that signed it on last, and a ticket to one device.
- Signing off, and a `410` from the relay, take only the ticket and the key and drop what was still waiting. The choice
  stays and comes back with the next `PUT`. A device that signs on again gets nothing old.
- Revoking the API key or deleting the account removes the device with its choice. A locked account and an expired key
  get nothing.
- At most 20 devices per account; the one that has not signed on for the longest time goes first.
- The first choice follows the web push switches in the profile: none set means everything is on. After that the two
  are separate.

## Kinds

| Group | Kind | For | Leads to |
|---|---|---|---|
| `requests` | `download_complete`, `request_decided`, `watch`, `feedback_reply` | everyone | `title` |
| `decide` | `request_pending` | approvers | `approvals` |
| `decide` | `child_wish` | accounts with children | `wishes` |
| `decide` | `storage_release` | administrators | `releases` |
| `account` | `ticket_reply` | everyone | `ticket` |
| `account` | `storage` | everyone | `storage` |
| `account` | `mediaserver_reconnect` | accounts linked to a media server | `app` |
| `admin` | `feedback` | approvers | `ratings` |
| `admin` | `ticket_new` | administrators | `ticket` |
| `admin` | `user_imported` | administrators | `users` |

## What arrives

The push carries `enc`: standard base64 of an ephemeral X25519 public key (32 bytes), a nonce (12) and the ciphertext
with its tag. The key is HKDF-SHA256 over the shared secret, without salt, with the info `nexview-push-v1`, 32 bytes;
the cipher is ChaCha20-Poly1305 without additional data. Inside is compact JSON:

```json
{
  "type": "download_complete",
  "title": "Your title is ready",
  "subtitle": "Dune (2021)",
  "text": "",
  "place": "title",
  "media_type": "movie",
  "tmdb_id": 438631
}
```

`type` is the kind, or `test`. `title` and `subtitle` have at most 120 characters, `text` 400; `subtitle` and `text`
can be empty. No Markdown.

`place` says where a tap leads. An app that does not know a place just opens.

| `place` | Fields | |
|---|---|---|
| `title` | `media_type` (`movie`, `tv`), `tmdb_id` | the title |
| `ticket` | `ticket_id` | the ticket |
| `approvals` | | requests waiting for approval |
| `wishes` | | wishes of the children |
| `ratings` | | ratings of others |
| `releases` | | titles handed back |
| `storage` | | my storage |
| `users` | | accounts |
| `requests` | | my requests, when the title is not known |
| `app` | | nowhere in particular |

A notification that did not get through is tried three times within about half a minute. The same notification always
has the same `collapse` value, so a repeat replaces the first one instead of standing next to it.
