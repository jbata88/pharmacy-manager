/* Every Save (a button marked data-f2, by mouse or F2) first asks "Are you sure you want to save?".
   Yes (Enter, Y or F2) saves; No (Esc or N) keeps the user on the same page with everything as typed.
   The dialog is plain DOM, so the runtime translator puts it in Arabic like the rest of the app. */
import { getLang } from '../i18n'

let open = false
let pass: HTMLButtonElement | null = null

function ask(btn: HTMLButtonElement) {
  if (open) return
  open = true
  const back = document.activeElement as HTMLElement | null
  const wrap = document.createElement('div')
  wrap.className = 'confirm-back'
  wrap.innerHTML = `<div class="confirm-box" role="alertdialog" aria-modal="true">
    <div class="confirm-title">Confirm</div>
    <p class="confirm-q">Are you sure you want to save?</p>
    <div class="confirm-btns"><button type="button" class="primary confirm-yes">Yes</button><button type="button" class="confirm-no" data-no-tr>${getLang() === 'ar' ? 'لا' : 'No'}</button></div></div>`
  document.body.appendChild(wrap)
  const yes = wrap.querySelector<HTMLButtonElement>('.confirm-yes')!
  const no = wrap.querySelector<HTMLButtonElement>('.confirm-no')!
  const close = (save: boolean) => {
    window.removeEventListener('keydown', keys, true)
    wrap.remove(); open = false
    if (save && btn.isConnected && !btn.disabled) { pass = btn; btn.click(); pass = null }
    else if (back?.isConnected) back.focus()
  }
  const keys = (e: KeyboardEvent) => {
    if (e.key === 'Enter' && document.activeElement === no) { e.preventDefault(); e.stopImmediatePropagation(); close(false); return }
    if (e.key === 'Enter' || e.key === 'F2' || e.code === 'KeyY') { e.preventDefault(); e.stopImmediatePropagation(); close(true) }
    else if (e.key === 'Escape' || e.code === 'KeyN') { e.preventDefault(); e.stopImmediatePropagation(); close(false) }
    else if (e.key === 'Tab' || e.key.startsWith('Arrow')) { e.preventDefault(); e.stopImmediatePropagation(); (document.activeElement === yes ? no : yes).focus() }
    else e.stopImmediatePropagation()  // nothing else reaches the page while the question is open
  }
  window.addEventListener('keydown', keys, true)
  yes.onclick = () => close(true)
  no.onclick = () => close(false)
  wrap.addEventListener('mousedown', e => { if (e.target === wrap) e.preventDefault() })
  yes.focus()
}

export function startConfirmSave() {
  document.addEventListener('click', e => {
    const btn = (e.target as HTMLElement | null)?.closest?.('button[data-f2]') as HTMLButtonElement | null
    if (!btn || btn === pass || btn.disabled) return
    e.preventDefault(); e.stopImmediatePropagation()
    ask(btn)
  }, true)
  // F2 while the question is open must not press Save again behind it
  window.addEventListener('keydown', e => { if (open && e.key === 'F2') { e.preventDefault(); e.stopImmediatePropagation() } }, true)
}
