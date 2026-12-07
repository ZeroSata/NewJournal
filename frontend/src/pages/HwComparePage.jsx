import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  ArrowLeftRight, ArrowLeft, SearchX, FileDown, Copy, Check, Download,
  RefreshCw, UserRound, ShieldCheck, Eye, EyeOff, UploadCloud,
} from 'lucide-react'
import { useI18n } from '../i18n/I18nContext'
import { useSettings } from '../settings/SettingsContext'
import { collectGuestHw, collectMyHw, getGuest, invalidateMyHwCache, subscribeGuest } from '../api/sessionApi'
// Переиспользуем модалку сдачи со страницы ДЗ — быстрое «Сдать» в строке сравнения
import { SubmitModal } from './HomeworkPage'
import { Spinner, Tag, MarkPill, Empty, ErrorBox } from '../components/ui'
import { FriendAuthPanel, copyText, BUCKET_TAG } from '../components/TakeHw'
import { hwBucket, normalize, daysUntil } from '../utils/format'

/**
 * Режим B — «сравнение»: журнал друга рядом с твоим.
 * Матчинг по id задания (проверено живьём: у одной группы id совпадают),
 * строки, где у друга есть сдача, а у тебя нет — вверху списка.
 * Данные друга живут в состоянии страницы, при уходе со страницы — исчезают.
 */

// Есть ли у работы то, что можно «взять»: файл или текст ответа
function hasPayload(item) {
  const hs = item?.homework_stud
  if (!hs) return false
  // автоединица за просрочку — это не сдача, брать нечего
  if (hs.auto_mark && Number(hs.mark) === 1) return false
  return Boolean(hs.file_path || String(hs.stud_answer || '').trim())
}

function Side({ item, side, t, fmtShort }) {
  if (!item) {
    return <span className="cmp-none">{t('cmpNoTask')}</span>
  }
  const hs = item.homework_stud
  const bucket = hwBucket(item)
  const tag = BUCKET_TAG[bucket]
  const mark = hs?.mark
  return (
    <div className="cmp-side">
      <div className="flex flex-wrap items-center gap-1.5">
        <Tag kind={tag.kind}>{t(tag.key)}</Tag>
        {mark != null && <MarkPill mark={mark} />}
        {hs?.auto_mark && mark != null && <span className="text-xs text-muted">({t('hwAutoMark')})</span>}
      </div>
      {hs?.file_path && (
        <a
          className="hw-attach"
          href={hs.file_path}
          target="_blank"
          rel="noreferrer"
          title={hs.filename || t(side === 'friend' ? 'takeHwFriendFile' : 'hwAttachMy')}
        >
          <span className="truncate" style={{ maxWidth: 180 }}>
            {hs.filename || t(side === 'friend' ? 'takeHwFriendFile' : 'hwAttachMy')}
          </span>
          <FileDown size={13} className="shrink-0" />
        </a>
      )}
      {!hs && <span className="text-xs text-muted">{t('cmpNotSubmitted')}</span>}
    </div>
  )
}

function Row({ row, highlight, onSubmitRow, t, fmtShort }) {
  const ref = useRef(null)
  const mine = row.mine
  const friend = row.friend
  const friendHas = hasPayload(friend)
  const mineHas = hasPayload(mine)
  // Ответ друга раскрывается внутри строки («Посмотреть ответ» вместо копирования)
  const [answerOpen, setAnswerOpen] = useState(false)
  const [copied, setCopied] = useState(false)
  const copiedTmr = useRef(null)
  const friendAnswer = String(friend?.homework_stud?.stud_answer || '').trim()
  // Файл САМОГО задания (само ДЗ от преподавателя), а не работа друга
  const taskFile = (mine || friend)?.file_path || null

  useEffect(() => {
    if (highlight && ref.current) {
      ref.current.scrollIntoView({ block: 'center' })
    }
  }, [highlight])

  useEffect(() => () => clearTimeout(copiedTmr.current), [])

  const copyAnswer = async () => {
    if (!friendAnswer) return
    if (await copyText(friendAnswer)) {
      setCopied(true)
      clearTimeout(copiedTmr.current)
      copiedTmr.current = setTimeout(() => setCopied(false), 1600)
    }
  }

  const left = (mine || friend) ? daysUntil((mine || friend).overdue_time) : null
  const overdue = left != null && left < 0

  return (
    <div ref={ref}>
      <div
        className={`cmp-row ${row.missingMine ? 'cmp-row--missing' : ''} ${highlight ? 'cmp-row--flash' : ''}`}
      >
      {/* Задание */}
      <div className="cmp-task min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          <Tag kind={(mine || friend)?.workType === 1 ? 'lab' : 'hw'}>
            {(mine || friend)?.workType === 1 ? t('hwTagLab') : t('hwTagHw')}
          </Tag>
          {friendHas && !mineHas && <Tag kind="new">{t('cmpTakeable')}</Tag>}
        </div>
        <div className="text-xs text-muted truncate">{(mine || friend)?.name_spec}</div>
        <div className="font-semibold text-[14px] leading-snug cmp-task__theme">{(mine || friend)?.theme}</div>
        {(mine || friend)?.overdue_time && (
          <div className="text-xs mt-0.5" style={{ color: overdue ? 'var(--danger)' : 'var(--text-muted)' }}>
            {t('hwDeadline')}: {fmtShort((mine || friend).overdue_time)}
          </div>
        )}
        {row.missingMine && <div className="text-xs mt-1" style={{ color: 'var(--warning)' }}>{t('cmpOnlyFriendHas')}</div>}
      </div>

      {/* У тебя + быстрое «Сдать»: посмотрел ответ друга — сразу отправляй */}
      <div className="cmp-cell">
        <div className="cmp-cell__label">{t('cmpMine')}</div>
        <Side item={mine} side="mine" t={t} fmtShort={fmtShort} />
        {mine && onSubmitRow && (
          <button
            type="button"
            className="btn btn--ghost !py-1.5 !px-3 text-xs"
            style={{ alignSelf: 'flex-start' }}
            onClick={() => onSubmitRow(row)}
            title={t('cmpSubmitHint')}
          >
            <UploadCloud size={13} />
            {t('cmpSubmit')}
          </button>
        )}
      </div>

      {/* У друга */}
      <div className="cmp-cell">
        <div className="cmp-cell__label">{t('cmpFriend')}</div>
        <Side item={friend} side="friend" t={t} fmtShort={fmtShort} />
        {friendHas && (
          <div className="flex flex-wrap gap-1.5 mt-1.5">
            {friendAnswer && (
              <button
                type="button"
                className="btn btn--ghost !py-1.5 !px-3 text-xs"
                onClick={() => setAnswerOpen(!answerOpen)}
                title={answerOpen ? t('takeHwHideAnswer') : t('takeHwViewAnswer')}
              >
                {answerOpen ? <EyeOff size={13} /> : <Eye size={13} />}
                {answerOpen ? t('takeHwHideAnswer') : t('takeHwViewAnswer')}
              </button>
            )}
            {/* «Скачать» качает файл САМОГО задания; работа друга — ссылкой «Файл друга» выше */}
            {taskFile && (
              <a
                className="btn btn--ghost !py-1.5 !px-3 text-xs"
                href={taskFile}
                target="_blank"
                rel="noreferrer"
                title={t('takeHwDownloadTaskHint')}
              >
                <Download size={13} />
                {t('takeHwDownload')}
              </a>
            )}
          </div>
        )}
        </div>
      </div>

      {/* Раскрытый ответ друга — под всей строкой, на всю ширину */}
      {answerOpen && friendAnswer && (
        <div className="cmp-answer">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--text-muted)' }}>
              {t('takeHwFriendAnswer')}
            </span>
            <button type="button" className="btn btn--ghost !py-1 !px-2 text-xs" onClick={copyAnswer} title={t('takeHwCopy')}>
              {copied ? <Check size={12} /> : <Copy size={12} />}
              {copied ? t('takeHwCopied') : t('takeHwCopy')}
            </button>
          </div>
          <div className="hw-note">
            <span className="hw-note__text" style={{ whiteSpace: 'pre-wrap' }}>{friendAnswer}</span>
          </div>
        </div>
      )}
    </div>
  )
}

export default function HwComparePage() {
  const { t, fmtShort } = useI18n()
  const { settings } = useSettings()
  const [params] = useSearchParams()
  const highlightId = params.get('id') ? Number(params.get('id')) : null

  const [guest, setGuest] = useState(getGuest())
  useEffect(() => subscribeGuest(setGuest), [])

  const [mine, setMine] = useState(null) // массив работ основного аккаунта
  const [friendHw, setFriendHw] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [onlyMissing, setOnlyMissing] = useState(true)
  const [search, setSearch] = useState('')
  const [copiedLinks, setCopiedLinks] = useState(false)
  const [copiedTmr, setCopiedTmr] = useState(null)
  // Строка, с которой открыли быструю сдачу (модалка SubmitModal)
  const [submitRow, setSubmitRow] = useState(null)
  // Живой счётчик сбора журналов { my, friend } — виден вместо статики
  const [progress, setProgress] = useState(null)
  // Однопоточный сбор: guestLogin эмитит состояние дважды (токены → user-info),
  // плюс onChanged после входа — без guard-a load() стартовал бы трижды
  // параллельно, и шквал запросов снова упирался бы в 429
  const loadingRef = useRef(false)

  const load = useCallback(async (force = false) => {
    if (loadingRef.current) return
    if (!getGuest()) {
      setMine(null)
      setFriendHw(null)
      return
    }
    loadingRef.current = true
    setBusy(true)
    setError(null)
    setProgress(null)
    try {
      // Свои и чужие списки собираем ПАРАЛЛЕЛЬНО: общий пейсинг в sessionApi
      // держит суммарный темп запросов безопасным (429 обрабатывается там же,
      // с адаптивным замедлением), а полный сбор занимает вдвое меньше времени.
      const [myList, friendList] = await Promise.all([
        collectMyHw(force, (n) => setProgress((p) => ({ my: n, friend: p?.friend ?? 0 }))),
        collectGuestHw(force, (n) => setProgress((p) => ({ my: p?.my ?? 0, friend: n }))),
      ])
      setMine(myList)
      setFriendHw(friendList)
    } catch (e) {
      setError(e?.message || t('cmpLoadFail'))
    } finally {
      loadingRef.current = false
      setBusy(false)
      setProgress(null)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => { load() }, [guest, load])

  // Тихая синхронизация «своих» работ в фоне: без спиннера и без блокировки
  // таблицы — оптимистичная версия остаётся на экране, пока едут свежие данные
  const refreshMineQuiet = useCallback(async () => {
    try {
      const myList = await collectMyHw(true)
      if (getGuest()) setMine(myList)
    } catch { /* оставляем оптимистичную версию до следующего обновления */ }
  }, [])

  // Оптимистичное обновление строки после сдачи: статусы меняются мгновенно
  // (бейдж «можно взять» гаснет), детали подтянет тихая синхронизация
  const patchMineSubmitted = useCallback((row, { answer, hasFile }) => {
    setMine((cur) => {
      if (!cur) return cur
      const idx = cur.findIndex((it) => it?.id === row.id)
      if (idx < 0) return cur
      const stub = {
        ...(cur[idx].homework_stud || {}),
        auto_mark: false,
        mark: null,
        stud_answer: answer || (hasFile ? '…' : ''),
        file_path: null,
        filename: null,
      }
      const copy = cur.slice()
      copy[idx] = { ...cur[idx], homework_stud: stub }
      return copy
    })
  }, [])

  // Строки сравнения: объединение по id задания
  const rows = useMemo(() => {
    if (!mine || !friendHw) return []
    const byId = new Map()
    for (const it of mine) {
      if (it?.id == null) continue
      byId.set(it.id, { id: it.id, mine: it, friend: null })
    }
    for (const it of friendHw) {
      if (it?.id == null) continue
      const row = byId.get(it.id)
      if (row) row.friend = it
      else byId.set(it.id, { id: it.id, mine: null, friend: it })
    }
    return [...byId.values()]
  }, [mine, friendHw])

  const stats = useMemo(() => {
    const friendFiles = rows.filter((r) => r.friend?.homework_stud?.file_path).length
    const friendDone = rows.filter((r) => r.friend?.homework_stud).length
    const takeable = rows.filter((r) => hasPayload(r.friend) && !hasPayload(r.mine)).length
    return { total: rows.length, friendDone, friendFiles, takeable }
  }, [rows])

  const visible = useMemo(() => {
    const q = normalize(search)
    const out = rows
      .filter((r) => {
        // строка, к которой пришли с карточки (?id=…), видна всегда —
        // иначе подсветка не сработает и пользователь её не найдёт
        if (r.id === highlightId) return true
        if (onlyMissing && !(hasPayload(r.friend) && !hasPayload(r.mine))) return false
        if (!q) return true
        const src = r.mine || r.friend
        return (
          normalize(src?.theme).includes(q) ||
          normalize(src?.name_spec).includes(q)
        )
      })
      .sort((a, b) => {
        const ra = hasPayload(a.friend) && !hasPayload(a.mine) ? 0 : 1
        const rb = hasPayload(b.friend) && !hasPayload(b.mine) ? 0 : 1
        if (ra !== rb) return ra - rb
        const da = (a.mine || a.friend)?.overdue_time || ''
        const db = (b.mine || b.friend)?.overdue_time || ''
        return String(db).localeCompare(String(da))
      })
    return out
  }, [rows, onlyMissing, search])

  // Массовое скачивание: скрытые iframe по числу файлов друга, которых
  // у тебя нет (сервер отдаёт файл с Content-Disposition — браузер качает)
  const downloadFriendFiles = () => {
    const urls = visible
      .filter((r) => r.friend?.homework_stud?.file_path && !r.mine?.homework_stud?.file_path)
      .map((r) => r.friend.homework_stud.file_path)
    if (!urls.length) return
    urls.forEach((u, i) => {
      setTimeout(() => {
        const f = document.createElement('iframe')
        f.style.display = 'none'
        f.src = u
        document.body.appendChild(f)
        setTimeout(() => f.remove(), 20000)
      }, i * 500)
    })
  }

  const copyAllLinks = async () => {
    const urls = visible
      .filter((r) => r.friend?.homework_stud?.file_path)
      .map((r) => r.friend.homework_stud.file_path)
    if (!urls.length) return
    if (await copyText(urls.join('\n'))) {
      setCopiedLinks(true)
      clearTimeout(copiedTmr)
      setCopiedTmr(setTimeout(() => setCopiedLinks(false), 1600))
    }
  }

  // Обмен ДЗ выключен в настройках: по прямой ссылке показываем подсказку вместо панели
  if (!settings.takeHwEnabled) {
    return (
      <main className="page">
        <h1 className="page__title">
          <ArrowLeftRight size={22} className="inline-block mr-2 -mt-1" />
          {t('cmpTitle')}
        </h1>
        <div className="card">
          <Empty text={t('cmpDisabled')} icon={ShieldCheck} />
        </div>
      </main>
    )
  }

  return (
    <main className="page">
      <div className="flex items-center gap-3 flex-wrap">
        <h1 className="page__title !mb-0">
          <ArrowLeftRight size={22} className="inline-block mr-2 -mt-1" />
          {t('cmpTitle')}
        </h1>
        <Link to="/homework" className="btn btn--ghost !py-2 !px-3 text-xs">
          <ArrowLeft size={14} />
          {t('cmpBack')}
        </Link>
      </div>
      <p className="page__subtitle">{t('cmpSubtitle')}</p>

      <div className="card mb-4">
        <FriendAuthPanel compact onChanged={load} />
        {guest && (
          <div className="flex flex-wrap items-center gap-2 mt-3 pt-3" style={{ borderTop: '1px solid var(--border)' }}>
            <span className="text-xs text-muted">
              {t('cmpSummary', { n: stats.total, m: stats.friendDone, k: stats.friendFiles, x: stats.takeable })}
            </span>
            <div className="flex-1" />
            <button className="btn btn--ghost !py-1.5 !px-3 text-xs" onClick={() => load(true)} disabled={busy}>
              <RefreshCw size={13} />
              {t('cmpRefresh')}
            </button>
            <button className="btn btn--ghost !py-1.5 !px-3 text-xs" onClick={copyAllLinks} disabled={busy}>
              {copiedLinks ? <Check size={13} /> : <Copy size={13} />}
              {copiedLinks ? t('takeHwCopied') : t('cmpCopyLinks')}
            </button>
            <button className="btn btn--primary !py-1.5 !px-3 text-xs" onClick={downloadFriendFiles} disabled={busy}>
              <FileDown size={13} />
              {t('cmpDownloadAll')}
            </button>
          </div>
        )}
      </div>

      {!guest ? (
        <div className="card">
          <Empty text={t('cmpNeedFriend')} icon={UserRound} />
        </div>
      ) : busy ? (
        <div className="flex flex-col items-center gap-2 py-8">
          <Spinner />
          <span className="text-xs text-muted">
            {progress
              ? t('cmpLoadingProgress', { a: progress.my, b: progress.friend })
              : t('cmpLoading')}
          </span>
        </div>
      ) : error ? (
        <div className="card">
          <ErrorBox title={error} onRetry={load} />
        </div>
      ) : rows.length === 0 ? (
        <div className="card">
          <Empty text={t('cmpNoRows')} icon={SearchX} />
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 mb-3">
            <span className="text-xs text-muted font-semibold uppercase tracking-wide mr-1">{t('cmpShow')}</span>
            <button
              className={`chip ${onlyMissing ? 'is-active' : ''}`}
              onClick={() => setOnlyMissing(true)}
              aria-pressed={onlyMissing}
            >
              {t('cmpOnlyMissing')}
            </button>
            <button
              className={`chip ${!onlyMissing ? 'is-active' : ''}`}
              onClick={() => setOnlyMissing(false)}
              aria-pressed={!onlyMissing}
            >
              {t('cmpAll')}
            </button>
            <div className="flex-1" />
            <input
              className="field !w-auto !py-1.5 text-sm"
              style={{ minWidth: 180 }}
              placeholder={t('cmpSearch')}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label={t('cmpSearch')}
            />
          </div>

          {/* Шапка таблицы — только на широких экранах */}
          {visible.length > 0 && (
            <div className="cmp-head">
              <div>{t('cmpColTask')}</div>
              <div>{t('cmpMine')}</div>
              <div>{t('cmpFriend')}</div>
            </div>
          )}

          {visible.length === 0 ? (
            <div className="card">
              <Empty text={t('cmpNothingFound')} icon={SearchX} />
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {visible.map((row) => (
                <Row
                  key={`${row.id}-${row.mine ? 'm' : ''}${row.friend ? 'f' : ''}`}
                  row={row}
                  highlight={highlightId === row.id}
                  onSubmitRow={setSubmitRow}
                  t={t}
                  fmtShort={fmtShort}
                />
              ))}
            </div>
          )}
        </>
      )}

      {/* Быстрая сдача ДЗ прямо из строки сравнения */}
      {submitRow?.mine && (
        <SubmitModal
          hw={submitRow.mine}
          retake={false}
          onClose={() => setSubmitRow(null)}
          onDone={(m) => {
            if (m?.ok) {
              // мгновенно правим строку и тихо синхронизируемся в фоне:
              // после сдачи не нужно ждать перекачку обоих журналов
              patchMineSubmitted(submitRow, m)
              invalidateMyHwCache()
              refreshMineQuiet()
            }
          }}
        />
      )}
    </main>
  )
}
