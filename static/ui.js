const get = id => document.getElementById(id)
const content = get('workspace-content')
let busy = false
let poll = null
let noticeTimeout
const updates = 'BroadcastChannel' in window ? new BroadcastChannel('khims-visits') : null
const flash = document.querySelector('[data-flash]')
if (flash) {
 setTimeout(() => flash.remove(), 4000)
 if (flash.textContent.includes('Registered')) updates?.postMessage('updated')
}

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
 if (!dialog) {
  flash?.remove()
  clearTimeout(noticeTimeout)
  noticeTimeout = setTimeout(() => { notice.hidden = true }, error ? 8000 : 3500)
 }
}

async function refresh(signal, submitted) {
 const response = await fetch(location.href, {signal})
 if (!response.ok || response.redirected) throw new Error('Reload the page to reconnect.')
 const next = new DOMParser().parseFromString(await response.text(), 'text/html')
 if (signal && (signal.aborted || busy || content.querySelector('dialog[open], form:focus-within'))) return
 const updated = next.getElementById('workspace-content')
 if (!updated) throw new Error('Reload the page to reconnect.')

 const panel = content.querySelector('.scroll')
 const offset = panel ? [panel.scrollLeft, panel.scrollTop] : null
 const openRecords = new Set([...content.querySelectorAll('details[open]')].map(item => item.dataset.record))
 for (const item of updated.querySelectorAll('details[data-record]')) {
  item.open = openRecords.has(item.dataset.record)
 }
 const position = [window.scrollX, window.scrollY]
 if (get('lookup')) {
  get('lookup').replaceWith(updated.querySelector('#lookup'))
 } else {
  // Preserve any other forms the staff member is still filling out.
  for (const draft of content.querySelectorAll('form[data-dirty]')) {
   if (draft === submitted) continue
   const record = draft.closest('details[data-record]')
   if (!record) continue
   const replacement = updated.querySelector('details[data-record="' + record.dataset.record + '"]')
   const index = [...record.querySelectorAll('form')].indexOf(draft)
   const target = replacement?.querySelectorAll('form')[index]
   if (target) target.replaceWith(draft)
  }
  content.replaceChildren(...updated.childNodes)
 }
 filter()
 const newPanel = content.querySelector('.scroll')
 if (offset && newPanel) newPanel.scrollTo(...offset)
 window.scrollTo(...position)
}

document.addEventListener('click', event => {
 const opener = event.target.closest('[data-dialog]')
 if (opener) {
  const dialog = get(opener.dataset.dialog)
  dialog.querySelector('[data-error]')?.remove()
  const form = dialog.querySelector('form')
  form.reset()
  if (opener.dataset.select) form.elements.state.value = opener.dataset.select
  dialog.showModal()
 }
 const cancel = event.target.closest('[data-dismiss]')
 if (cancel) cancel.closest('dialog').close()
})

document.addEventListener('submit', async event => {
 const form = event.target
 const search = event.submitter?.name === 'search'
 if (!content?.contains(form) || (!search && !document.body.matches('.journey,.doctor,.nurse,.settings')) ||
     form.method !== 'post') return
 event.preventDefault()
 if (busy) return
 let confirmation = form.dataset.confirm || event.submitter?.dataset.confirm
 const status = form.querySelector('select[name=state]')
 if (status && status.value !== status.dataset.current && !event.submitter?.name) {
  if (status.value === status.dataset.consult) confirmation = 'Start or reopen this consultation? This may infer a previous exit.'
  if (status.value === status.dataset.complete) confirmation = 'Complete the consultation now?'
 }
 if (event.submitter?.name === 'correct') confirmation = 'Record this corrected exit time?'
 if (confirmation && !window.confirm(confirmation)) return
 const data = new FormData(form, event.submitter || undefined)
 const revision = form.dataset.revision || form.closest('[data-revision]')?.dataset.revision
 if (revision && !data.has('category')) data.set('revision', revision)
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
  if (!search) updates?.postMessage("updated")
  try {
   await refresh(undefined, form)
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
 if (form?.closest('details[data-record]')) {
  form.dataset.dirty = 'true'
  form.dataset.revision = form.closest('[data-revision]').dataset.revision
 }
 const output = form?.querySelector('output')
 if (output) {
  const height = Number(form.elements.height.value)
  const weight = Number(form.elements.weight.value)
  output.value = 'BMI ' + (height > 0 && weight > 0 ? (weight / (height / 100) ** 2).toFixed(1) : '—')
 }
})

if (document.body.matches('.home,.journey,.doctor,.nurse,.follow,.analytics')) {
 async function syncBoard() {
  if (busy || content.querySelector('dialog[open], form:focus-within')) return
  poll?.abort()
  const request = new AbortController()
  poll = request
  try {
   await refresh(request.signal)
  } catch (error) {
   if (!request.signal.aborted) notify('Live update failed. Check your connection.', true)
  } finally {
   if (poll === request) poll = null
  }
 }
 updates?.addEventListener('message', syncBoard)
 document.addEventListener('visibilitychange', () => { if (!document.hidden) syncBoard() })
 setInterval(() => { if (!document.hidden) syncBoard() }, 30000)
}
