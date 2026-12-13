const get = id => document.getElementById(id)
const content = get('workspace-content')
let busy = false
let poll = null

function filter() {
 const table = content?.querySelector('tbody')
 if (!get('find') || !table) return
 const key = get('sort').value.toLowerCase()
 const query = get('find').value.trim().toLowerCase()
 let count = 0
 const rows = [...table.rows].sort(({dataset: a}, {dataset: b}) =>
  key === 'name' ? a.name.localeCompare(b.name) : a[key] - b[key])
 for (const row of rows) {
  const d = row.dataset
  const matches = d.name.toLowerCase().includes(query) ||
   ('#' + d.token.padStart(3, '0')).includes(query)
  row.hidden = !matches || ['hall', 'status'].some(k => get(k).value && get(k).value !== d[k])
  if (!row.hidden) count++
  table.append(row)
 }
 get('empty').hidden = count > 0
}

for (const key of ['find', 'sort', 'hall', 'status']) get(key)?.addEventListener('input', filter)

function notify(message, error = false) {
 const dialog = document.querySelector('dialog[open]')
 let notice = dialog?.querySelector('[data-error]') || get('feedback')
 if (dialog && !notice.closest('dialog')) {
  notice = document.createElement('p')
  notice.dataset.error = ''
  notice.setAttribute('role', 'alert')
  dialog.prepend(notice)
 }
 notice.textContent = message
 notice.classList.toggle('error', error)
 notice.hidden = false
}

async function refresh(signal) {
 const response = await fetch(location.href, {signal})
 if (!response.ok || response.redirected) throw new Error('Reload the page to reconnect.')
 const next = new DOMParser().parseFromString(await response.text(), 'text/html')
 if (signal && (busy || content.querySelector('dialog[open], details[open], :focus'))) return
 const updated = next.getElementById('workspace-content')
 if (!updated) throw new Error('Reload the page to reconnect.')

 const panel = content.querySelector('.scroll')
 const offset = panel ? [panel.scrollLeft, panel.scrollTop] : null
 const openRecords = new Set([...content.querySelectorAll('details[open]')].map(item => item.dataset.record))
 for (const item of updated.querySelectorAll('details[data-record]')) {
  item.open = openRecords.has(item.dataset.record)
 }
 const position = [window.scrollX, window.scrollY]
 content.replaceChildren(...updated.childNodes)
 filter()
 const newPanel = content.querySelector('.scroll')
 if (offset && newPanel) newPanel.scrollTo(...offset)
 window.scrollTo(...position)
}

document.addEventListener('click', event => {
 const opener = event.target.closest('[data-dialog]')
 if (opener) get(opener.dataset.dialog).showModal()
 const cancel = event.target.closest('[data-dismiss]')
 if (cancel) cancel.closest('dialog').close()
})

document.addEventListener('submit', async event => {
 const form = event.target
 if (!content?.contains(form) || !document.body.matches('.journey,.doctor,.nurse,.settings') ||
     form.method !== 'post') return
 event.preventDefault()
 if (busy) return
 const confirmation = form.dataset.confirm || event.submitter?.dataset.confirm
 if (confirmation && !window.confirm(confirmation)) return
 const data = new FormData(form, event.submitter || undefined)
 poll?.abort()
 busy = true
 const button = event.submitter
 if (button) button.disabled = true
 try {
  const response = await fetch(form.action, {method: 'POST', body: data, headers: {Accept: 'application/json'}})
  if (response.redirected || response.status === 403) throw new Error('Access denied or session expired. Reload to reconnect.')
  if (!response.headers.get('Content-Type')?.includes('application/json')) throw new Error('The server could not confirm the update.')
  const result = await response.json()
  if (!response.ok) throw new Error(result.message)
  form.closest('dialog')?.close()
  notify(result.message)
  try {
   await refresh()
  } catch {
   notify('Saved successfully. Reload to view the updated record.', true)
  }
 } catch (error) {
  notify(error.message, true)
 } finally {
  if (button) button.disabled = false
  busy = false
 }
})

document.addEventListener('input', event => {
 const form = event.target.form
 const output = form?.querySelector('output')
 if (output) {
  const height = Number(form.elements.height.value)
  const weight = Number(form.elements.weight.value)
  output.value = 'BMI ' + (height > 0 && weight > 0 ? (weight / (height / 100) ** 2).toFixed(1) : '—')
 }
})

if (document.body.matches('.home,.journey,.doctor,.nurse,.follow,.analytics')) {
 setInterval(async () => {
  if (busy || poll || document.hidden || content.querySelector('dialog[open], details[open], :focus')) return
  poll = new AbortController()
  try { await refresh(poll.signal) } catch { /* Keep the current view if polling fails. */ }
  finally { poll = null }
 }, 30000)
}
