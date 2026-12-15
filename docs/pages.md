# Nex Pages

A Page is a private application in one Nex account. Open **Pages** in the iPhone tray or Mac sidebar. Search by title or use **More Pages** to fetch another 40 entries. The directory has no fixed Page count.

## Create or change a Page

1. Choose **New Page**, enter a title and choose an icon. Use **Ask Nex** to describe the app, or open **Code** to edit the files. You can also start in Chat or voice and follow the link in the private answer.
2. Try the draft in the live preview. On iPhone use **Preview**. Mac shows the preview beside the editor. A preview can use the Page's last saved snapshot. New bindings start empty until saved. Preview state lasts for that rendering and external actions are disabled.
3. Ask for another change, or correct the source directly. The timer shows how long generation has been running. If the preview fails, edit the description and choose **Retry**, or use **Keep draft** to reopen the files and description on either device. Keeping a description does not submit it. Nex saves successful draft turns for follow-up questions. Closing an editor does not activate a draft.
4. Choose **Save**. Review the declared sources, queries, schedule and actions. These determine which existing services Nex may contact. Check public search terms and tool arguments carefully before saving.
5. Use the Page menu to rename, change the icon, duplicate, restore or delete. Restoration opens the previous saved code and configuration as a draft. Saving it keeps the current user state. A duplicate starts as a separate draft with a copy of the state and recurring updates off.

Pages requires a signed-in, unlocked connection to the updated Excalibur service. It is enabled by default under **Settings → Workspace features**. Turning it off pauses jobs and closes viewers. Older servers leave Pages unavailable. No additional app, model, service, JavaScript package or provider key is required.

## JavaScript API v1

Enter a body fragment in **HTML**, plain rules in **CSS** and a script in **JS**. WebKit inserts the fragment and styles before running the script. Use `addEventListener` for controls. Use `textContent` or other safe DOM APIs for untrusted data. Avoid loading markup from mail, research or tool results.

| Member | Behavior |
| --- | --- |
| `nex.version` | The number `1`. |
| `nex.data` | Object keyed by saved binding ID. A key may be absent before the first successful refresh. |
| `nex.state` | Last accepted JSON value. Initially `{}`. Treat it as read-only and use a new object for changes. |
| `await nex.saveState(value)` | Replace this Page's entire state on the current revision. Catch failures and reload on a conflict. |
| `nex.onData((data, state) => …)` | Subscribe to snapshot and synchronized state changes. Returns an unsubscribe function. Render once initially too. |
| `await nex.requestAction(id, input)` | Call synchronously inside a trusted click listener with a declared ID and JSON object. Nex displays the exact operation for approval. Inspect the returned receipt and handle rejection. |

### Small working example

For a reading list, paste this into **HTML**.

```html
<form><label>Book <input name="book" required maxlength="150"></label>
  <button>Add</button></form>
<ol></ol>
<p role="status"></p>
```

Use these rules in **CSS**.

```css
body { font: 1rem system-ui; max-width: 38rem; margin: auto; padding: 1rem }
input, button { font: inherit; padding: .5rem }
li { margin-block: .5rem }
```

Use this script in **JS**. Leave both declaration arrays empty.

```js
const form = document.querySelector('form')
const list = document.querySelector('ol')
const message = document.querySelector('[role=status]')
function render() {
  list.replaceChildren()
  for (const title of nex.state.books || []) {
    const row = document.createElement('li')
    row.textContent = title
    list.append(row)
  }
}
form.addEventListener('submit', async event => {
  event.preventDefault()
  const title = form.elements.book.value.trim()
  if (!title) return
  const button = form.querySelector('button')
  button.disabled = true
  try {
    await nex.saveState({ ...nex.state, books: [...(nex.state.books || []), title] })
    form.reset()
    message.textContent = ''
    render()
  } catch (error) {
    message.textContent = error.message
  } finally {
    button.disabled = false
  }
})
nex.onData(render)
render()
```

## Sources and refreshes

**Sources** is a JSON array. Use stable, distinct IDs beginning with a lowercase letter followed by lowercase letters, digits or underscores, up to 40 characters. **Page API and tools** lists the account's available sources, actions and connected tool schemas.

```json
[
  {"id":"today","source":"daybook","date":"today","limit":100},
  {"id":"activity","source":"activities","date":"today"},
  {"id":"papers","source":"web","query":"urban gardens"},
  {"id":"mail","source":"gmail","priority":true,"unread":true}
]
```

| Source | Selection |
| --- | --- |
| `daybook`, `activities` | Local date, grouped recordings with counts and briefing, or timed activity periods. |
| `archive`, `memory` | Search recordings and main dialogue, or active memory facts. An explicit memory `file` selects `memory`, `now` or `soul`. |
| `goals`, `files`, `feed` | Goal records, available file metadata and text, or a saved news edition. |
| `calendar`, `ticktick`, `agenda`, `gmail` | Existing authorized account readers. Priority mail uses local triage. |
| `weather`, `web` | Saved area or named city, public research with URLs, or dated news. |
| Configured MCP alias | A permitted read-only tool with an `arguments` object matching its advertised schema. Scheduled calls also require scheduled access. |

A date can be `today`, `yesterday`, `tomorrow` or an ISO calendar date where supported. A binding can select a window with `offset` (default 0) and `limit` (default 100, maximum 200). Add a second binding with another offset for more rows. Existing providers may have smaller result windows. A Page cannot dynamically send a query from JavaScript.

Read `nex.data.today?.items ?? []` for the first binding above. Datasets include `offset`, `has_more`, `total` (null when unknown), `complete`, `updated`, `sources` and `status`. Only use a known total or a complete set for exact counts. Source IDs or citation URLs appear when available. Show URLs as text. External navigation is disabled.

Nex shows the previous snapshot while refreshing on open. Manual refreshes and overlapping requests share a job. Optional intervals are 15 minutes, hourly, daily and weekly, anchored to the saved time and time zone. The Goals switch pauses recurring work. A source can be `ok`, `partial`, `stale` with previous rows, or `unavailable`. Check `complete` even when status is `ok`. A refresh changes only data and scheduling metadata.

## Actions

**Actions** is another JSON array. For example, with TickTick write access, add `[{"id":"add_book","tool":"create_task"}]`. A button's click handler can call `await nex.requestAction('add_book', {title: 'Read the next chapter'})`. Handle `status` values such as `ok`, `error`, `denied` and an in-progress `approved_once`. If the outcome is uncertain, check the destination before requesting a new operation.

Built-in action names are `send_email`, `create_event`, `create_task` and `complete_task`. Available tools depend on connected-account settings. Gmail archiving requires a configured write tool that provides that operation. A declaration never grants access. The server validates and reviews each request through Sentinel. Only an explicit native **Allow once** can dispatch the reviewed arguments. A pending decision expires after ten minutes.

## Limits and isolation

- Each source file is limited to 128 KiB. Each declarations array is limited to 12 entries and 32 KiB. The snapshot budget is 2 MiB per Page, divided among its bindings. User state is limited to 256 KiB and action input to 16 KiB. Keep writes sequential and debounce frequent input.
- Each rendering uses a fresh nonpersistent WebKit store, a scripts-only sandboxed frame, a policy allowing the approved script by hash, compiled blocking rules and native navigation controls. WebKit has no Nex credentials or endpoint access. Remote libraries, network calls, frames, downloads, file selection and device access are unavailable. Inline SVG, Canvas, CSS and data images work locally.
- Nex uses a browser-level isolation boundary. A stalled renderer can temporarily consume resources before the watchdog stops it. Reload the Page or open the editor and repair its code. Locking, disconnecting or changing workspaces removes the active viewer.
- Before release, repeat the offline, approval, lock and account-switch checks on the target OS versions. Use disposable accounts and synthetic data. Confirm a blocked request cannot reach a controlled test listener, a preview cannot write persistent state and a stale approval cannot run after editing or deleting the Page.
