import React, { useEffect, useRef, useState } from 'react'
import {
  Users, LogIn, LogOut, UserRound, X, FileDown, Copy, Check,
  SearchX, Clock, MessageSquare, FileUp, ShieldCheck, TriangleAlert,
} from 'lucide-react'
import { useI18n } from '../i18n/I18nContext'
import { guestLogin, guestLogout, getGuest, subscribeGuest, findGuestHw } from '../api/sessionApi'
import { Spinner, Tag, MarkPill } from './ui'
import { hwBucket, daysUntil } from '../utils/format'

/**
 * Обмен ДЗ с другом. Общая часть для обоих режимов:
 *  • FriendAuthPanel — вход в журнал друга (токены только в памяти вкладки);
 *  • TakeHwModal — режим «окно на карточке»: показать сдачу друга
 *    по конкретному заданию (текст, файл, оценка, комментарий).
 *
 * Данные друга НЕ кладутся ни в localStorage, ни в react-query —
 * кеш запросов персистится в localStorage и ответы друзей туда попадать не должны.
 */

// Метки бакетов для статуса работы (как BUCKET_META на странице ДЗ);
// экспортируется для страницы сравнения
export const BUCKET_TAG = {
  overdue: { kind: 'overdue', key: 'hwSectionOverdue' },
  dueSoon: { kind: 'soon', key: 'hwSectionDueSoon' },
  current: { kind: 'current', key: 'hwSectionCurrent' },
  checking: { kind: 'checking', key: 'hwSectionChecking' },
  checked: { kind: 'checked', key: 'hwSectionChecked' },
  deleted: { kind: 'deleted', key: 'hwSectionDeleted' },
}

/** Копирование в буфер с запасным вариантом для старых браузеров */
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    try {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      const ok = document.execCommand('copy')
      ta.remove()
      return ok
    } catch {
      return false
    }
  }
}

/** Панель «чужой журнал»: показывает, под кем вошли, либо форму входа */
export function FriendAuthPanel({ onChanged, compact = false }) {
  const { t } = useI18n()
  const [guest, setGuest] = useState(getGuest())
  useEffect(() => subscribeGuest(setGuest), [])
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const login = async (e) => {
    e.preventDefault()
    if (!username.trim() || !password) {
      setError(t('takeHwFillBoth'))
      return
    }
    setBusy(true)
    setError(null)
    try {
      await guestLogin(username.trim(), password)
      setPassword('')
      onChanged?.()
    } catch (err) {
      const s = err?.status
      setError(
        s === 400 || s === 401 || s === 404
          ? t('takeHwLoginFail')
          : (err?.message || t('takeHwLoginFail'))
      )
    } finally {
      setBusy(false)
    }
  }

  if (guest) {
    const name = guest.info?.full_name || username || t('takeHwGuestUnknown')
    return (
      <div className="cmp-auth cmp-auth--ok">
        <div className="cmp-auth__who">
          <UserRound size={15} className="shrink-0" />
          <span className="min-w-0 truncate">
            {t('takeHwLoggedInAs', { name, group: guest.info?.group_name || '—' })}
          </span>
        </div>
        <button
          type="button"
          className="btn btn--ghost !py-1.5 !px-3 text-xs shrink-0"
          onClick={() => { guestLogout(); onChanged?.() }}
        >
          <LogOut size={13} />
          {t('takeHwGuestExit')}
        </button>
      </div>
    )
  }

  return (
    <form onSubmit={login} className={`cmp-auth ${compact ? 'cmp-auth--compact' : ''}`}>
      <div className="cmp-auth__hint">{t('takeHwLoginHint')}</div>
      <div className="flex flex-wrap gap-2">
        <input
          className="field flex-1 !min-w-[150px]"
          placeholder={t('takeHwLogin')}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="off"
          aria-label={t('takeHwLogin')}
        />
        <input
          className="field flex-1 !min-w-[150px]"
          type="password"
          placeholder={t('takeHwPassword')}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="new-password"
          aria-label={t('takeHwPassword')}
        />
        <button type="submit" className="btn btn--primary !py-2 !px-4 text-sm" disabled={busy}>
          <LogIn size={15} />
          {busy ? '…' : t('takeHwEnter')}
        </button>
      </div>
      {error && (
        <div className="text-xs font-semibold" style={{ color: 'var(--danger)' }}>{error}</div>
      )}
      <div className="cmp-auth__note">
        <ShieldCheck size={13} className="shrink-0 mt-0.5" />
        <span>{t('takeHwConsent')}</span>
      </div>
    </form>
  )
}

/**
 * Режим A — «окно на карточке»: открывается с карточки ДЗ,
 * ищет это же задание в журнале друга и показывает его сдачу.
 */
export default function TakeHwModal({ hw, onClose }) {
  const { t, fmtShort } = useI18n()
  const [guest, setGuest] = useState(getGuest())
  const [phase, setPhase] = useState('idle') // idle | loading | found | notfound | error
  const [friendItem, setFriendItem] = useState(null)
  const [errMsg, setErrMsg] = useState(null)
  const [copied, setCopied] = useState(false)
  const copiedTmr = useRef(null)
  // Поиск запускается и по эмитам guestLogin (два раза), и по onChanged —
  // не даём гонять findGuestHw параллельно (шквал запросов → 429)
  const searchingRef = useRef(false)

  useEffect(() => subscribeGuest(setGuest), [])
  useEffect(() => () => clearTimeout(copiedTmr.current), [])

  const search = async () => {
    if (!getGuest() || searchingRef.current) return
    searchingRef.current = true
    setPhase('loading')
    setErrMsg(null)
    try {
      const item = await findGuestHw(hw?.id, hw?.workType)
      setFriendItem(item)
      setPhase(item ? 'found' : 'notfound')
    } catch (e) {
      setErrMsg(e?.message || t('takeHwFetchFail'))
      setPhase('error')
    } finally {
      searchingRef.current = false
    }
  }

  // Поиск запускается при входе друга и по кнопке «Искать заново»
  useEffect(() => {
    if (guest) search()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [guest])

  const copyAnswer = async () => {
    const text = String(friendItem?.homework_stud?.stud_answer || '').trim()
    if (!text) return
    if (await copyText(text)) {
      setCopied(true)
      clearTimeout(copiedTmr.current)
      copiedTmr.current = setTimeout(() => setCopied(false), 1600)
    }
  }

  const hs = friendItem?.homework_stud
  const friendBucket = friendItem ? hwBucket(friendItem) : null
  const friendTag = friendBucket ? BUCKET_TAG[friendBucket] : null
  const friendAnswer = String(hs?.stud_answer || '').trim()
  const hcRaw = friendItem?.homework_comment
  const hc = hcRaw && typeof hcRaw === 'object' ? hcRaw : null
  const teacherComment = String((hc ? hc.text_comment : hcRaw) || '').trim()
  const left = friendItem ? daysUntil(friendItem.overdue_time) : null

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4"
      style={{ background: 'rgba(0,0,0,0.45)' }}
      onClick={onClose}
    >
      <div
        className="card modal-card w-full"
        style={{ maxWidth: 560 }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={t('takeHwTitle')}
      >
        <div className="flex items-center justify-between mb-2">
          <h3 className="card__title !mb-0">
            <Users size={18} />
            {t('takeHwTitle')}
          </h3>
          <button className="icon-btn" onClick={onClose} aria-label={t('cancel')}>
            <X size={16} />
          </button>
        </div>
        <p className="text-xs text-muted mt-0 mb-3 truncate">
          {hw?.theme} · {hw?.name_spec}
        </p>

        {/* Кто смотрим: вошедший друг или форма входа */}
        <FriendAuthPanel compact onChanged={search} />

        <div className="modal-scroll flex flex-col gap-3 mt-3">
          {!guest ? (
            <div className="text-xs text-muted flex items-start gap-2">
              <Clock size={13} className="shrink-0 mt-0.5" />
              <span>{t('takeHwEnterFirst')}</span>
            </div>
          ) : phase === 'loading' ? (
            <div className="flex flex-col items-center gap-2 py-4">
              <Spinner />
              <span className="text-xs text-muted">{t('takeHwSearching')}</span>
            </div>
          ) : phase === 'notfound' ? (
            <div className="py-3 flex flex-col items-center gap-2">
              <SearchX size={22} style={{ color: 'var(--text-muted)' }} />
              <span className="text-sm font-semibold">{t('takeHwNotFound')}</span>
              <span className="text-xs text-muted">{t('takeHwNotFoundHint')}</span>
            </div>
          ) : phase === 'error' ? (
            <div className="error-box">
              <TriangleAlert size={14} className="shrink-0" />
              <span>{errMsg}</span>
            </div>
          ) : phase === 'found' ? (
            <>
              {/* Статус работы у друга + оценка */}
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-muted">{t('takeHwFriendStatus')}:</span>
                <Tag kind={friendTag.kind}>{t(friendTag.key)}</Tag>
                {hs?.mark != null && (
                  <span className="inline-flex items-center gap-1 text-xs">
                    {t('takeHwFriendMark')}: <MarkPill mark={hs.mark} />
                    {hs?.auto_mark && <span className="text-muted">({t('hwAutoMark')})</span>}
                  </span>
                )}
              </div>

              {left != null && (
                <div className="text-xs text-muted">
                  {t('hwDeadline')}: {fmtShort(friendItem.overdue_time)}
                  {left < 0 && <span style={{ color: 'var(--danger)' }}> · {t('hwOverdueBy', { n: Math.abs(left) })}</span>}
                </div>
              )}

              {/* Сдача друга: файл */}
              {hs?.file_path && (
                <div>
                  <div className="text-sm font-semibold mb-1.5">{t('takeHwFriendFile')}</div>
                  <a
                    className="hw-attach"
                    href={hs.file_path}
                    target="_blank"
                    rel="noreferrer"
                    title={hs.filename || t('takeHwFriendFile')}
                  >
                    <FileUp size={13} className="shrink-0" />
                    <span className="truncate" style={{ maxWidth: 220 }}>
                      {hs.filename || t('takeHwFriendFile')}
                    </span>
                    <FileDown size={13} className="shrink-0" />
                  </a>
                </div>
              )}

              {/* Сдача друга: текст */}
              {friendAnswer && (
                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <div className="text-sm font-semibold">{t('takeHwFriendAnswer')}</div>
                    <button
                      type="button"
                      className="btn btn--ghost !py-1.5 !px-3 text-xs"
                      onClick={copyAnswer}
                      title={t('takeHwCopy')}
                    >
                      {copied ? <Check size={13} /> : <Copy size={13} />}
                      {copied ? t('takeHwCopied') : t('takeHwCopy')}
                    </button>
                  </div>
                  <div className="hw-note">
                    <span className="hw-note__text" style={{ whiteSpace: 'pre-wrap' }}>{friendAnswer}</span>
                  </div>
                </div>
              )}

              {/* Ничего не сдано */}
              {!hs && (
                <div className="hw-note">
                  <Clock size={13} className="shrink-0" style={{ color: 'var(--warning)', marginTop: 2 }} />
                  <span className="hw-note__text">{t('takeHwNotSubmitted')}</span>
                </div>
              )}

              {/* Комментарий преподавателя у друга */}
              {teacherComment && (
                <div className="hw-note hw-note--teacher">
                  <MessageSquare size={13} className="shrink-0" style={{ color: 'var(--accent)', marginTop: 2 }} />
                  <div className="min-w-0 flex-1 hw-note__text" style={{ whiteSpace: 'pre-wrap' }}>
                    <b>{t('hwTeacherComment')}:</b> {teacherComment}
                  </div>
                </div>
              )}

              {/* Куда нажимать: повторить поиск (вдруг друг сдал только что) */}
              <div className="flex justify-end">
                <button
                  type="button"
                  className="btn btn--ghost !py-1.5 !px-3 text-xs"
                  onClick={search}
                  disabled={phase === 'loading'}
                >
                  {t('takeHwSearchAgain')}
                </button>
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  )
}
