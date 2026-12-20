import { getLang, setLang } from '../i18n'

/** English / Arabic switch. The choice is kept on this laptop and the page reloads in the other language. */
export function LangSwitch() {
  const lang = getLang()
  return (
    <div className="lang-switch" data-no-tr>
      <button type="button" className={lang === 'en' ? 'on' : ''} onClick={() => lang !== 'en' && setLang('en')}>English</button>
      <button type="button" className={lang === 'ar' ? 'on' : ''} onClick={() => lang !== 'ar' && setLang('ar')}>العربية</button>
    </div>
  )
}
