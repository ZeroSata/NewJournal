import { homeworkAttachment } from '../utils/homeworkFiles'
import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ClipboardList, FlaskConical, FileDown, ExternalLink, ChevronDown, ChevronUp, SearchX,
  UploadCloud, Trash2, FileUp, Clock, Star, X, CloudUpload, RefreshCw, Gem,
  CalendarDays, CheckCircle2, FileText, MessageSquare, UserRound, TriangleAlert,
  Paperclip, Users, ArrowLeftRight,
} from 'lucide-react'
import {
  apiHomeworkList, apiSubmitHomework, apiDeleteHomework, apiGroupHistory,
  apiHomeworkEvalTags, apiSaveHomeworkEvaluation,
} from '../api/endpoints'
import { useAuth } from '../auth/AuthContext'
import { useSettings } from '../settings/SettingsContext'
import { useI18n } from '../i18n/I18nContext'
import { qk } from '../api/queryKeys'
import TakeHwModal from '../components/TakeHw'
import { getGuest, findGuestHw, getCachedGuestHw } from '../api/sessionApi'
import { Card, Spinner, ErrorBox, Empty, SearchInput, Chip, Tag, MarkPill } from '../components/ui'
import { hwBucket, HW_BUCKETS, HW_STATUS_PARAM, normalize, daysUntil } from '../utils/format'

function useHomeworkInfinite(type, statusParam, groupId, specId) {
  return useInfiniteQuery({
    queryKey: qk.hwList({ type, status: statusParam, groupId, specId }),
    queryFn: ({ pageParam }) =>
      apiHomeworkList({ page: pageParam, status: statusParam, type, groupId, specId }),
    initialPageParam: 1,
    // Пагинация с защитой от дублей (поведение сервера проверено живьём):
    // часть работ сервер повторяет на КАЖДОЙ странице и признака конца
    // списка не отдаёт. Идём дальше только пока страница принесла хотя бы
    // одну работу с новым id — иначе список закончился.
    getNextPageParam: (last, allPages) => {
      const list = Array.isArray(last) ? last : []
      if (!list.length) return undefined
      const seen = new Set()
      for (const p of allPages.slice(0, -1)) {
        for (const it of Array.isArray(p) ? p : []) seen.add(it.id)
      }
      return list.some((it) => !seen.has(it.id)) ? allPages.length + 1 : undefined
    },
    staleTime: 2 * 60 * 1000,
  })
}

/** Склейка страниц без дублей: одни и те же работы приходят на разных страницах */
function dedupePages(data) {
  const out = []
  const seen = new Set()
  for (const it of (data?.pages || []).flat()) {
    if (it?.id == null || seen.has(it.id)) continue
    seen.add(it.id)
    out.push(it)
  }
  return out
}

// Правило оригинального сайта: на проверку нельзя отправить ДЗ, просроченные
// более чем на 200 дней (кнопку сдачи у таких работ не показываем вовсе)
const OVERDUE_SUBMIT_LIMIT_DAYS = 200

const BUCKET_META = {
  overdue: { sectionKey: 'hwSectionOverdue', tag: 'overdue' },
  dueSoon: { sectionKey: 'hwSectionDueSoon', tag: 'soon' }, // свой стиль, не как «На проверке»
  current: { sectionKey: 'hwSectionCurrent', tag: 'current' },
  checking: { sectionKey: 'hwSectionChecking', tag: 'checking' },
  checked: { sectionKey: 'hwSectionChecked', tag: 'checked' },
  // «Удалённые ДЗ» — работы, чью сдачу удалил преподаватель (серверный status=5):
  // студенту нужно выполнить их заново (delete_by_teach в оригинале)
  deleted: { sectionKey: 'hwSectionDeleted', tag: 'deleted' },
}

export default function HomeworkPage() {
  const { t, fmtShort } = useI18n()
  const { user } = useAuth()
  const { settings } = useSettings()
  const navigate = useNavigate()
  const groupId = user?.current_group_id
  const layoutClass = settings.compactHomework ? 'hw-list' : 'hw-grid'

  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState('all') // all | hw | lab
  const [statusFilter, setStatusFilter] = useState('all')
  const [subject, setSubject] = useState('all') // имя предмета

  const statusParam = statusFilter === 'all' ? undefined : HW_STATUS_PARAM[statusFilter]

  // Справочник предметов группы: id + название — для серверного фильтра spec_id
  const groupHistory = useQuery({
    queryKey: qk.groupHistory,
    queryFn: apiGroupHistory,
    staleTime: 30 * 60 * 1000,
    retry: 0,
  })
  const subjects = useMemo(() => {
    const out = []
    const seen = new Set()
    for (const g of Array.isArray(groupHistory.data) ? groupHistory.data : []) {
      for (const s of g.specs || []) {
        if (seen.has(s.name)) continue
        seen.add(s.name)
        out.push({ id: s.id, name: s.name })
      }
    }
    return out.sort((a, b) => a.name.localeCompare(b.name))
  }, [groupHistory.data])

  // Если у предмета известен id из справочника — фильтр уходит на сервер (spec_id);
  // для предметов без id работает клиентский фильтр по имени
  const specId = useMemo(
    () => subjects.find((s) => s.name === subject)?.id ?? undefined,
    [subjects, subject]
  )

  const hwQuery = useHomeworkInfinite(0, statusParam, groupId, specId)
  const labQuery = useHomeworkInfinite(1, statusParam, groupId, specId)

  // «Удалённые ДЗ» (серверный status=5): работы, чью сдачу удалил преподаватель,
  // чтобы студент выполнил их заново. Отдельный запрос всегда со status=5.
  // Когда пользователь выбирает фильтр «Удалённые», основной список уходит
  // с тем же status=5 — ключи запросов совпадают, лишнего обращения нет.
  const delHwQuery = useHomeworkInfinite(0, HW_STATUS_PARAM.deleted, groupId, specId)
  const delLabQuery = useHomeworkInfinite(1, HW_STATUS_PARAM.deleted, groupId, specId)

  // Страницы, склеенные без дублей (сервер повторяет работы между страницами)
  const hwItems = useMemo(() => dedupePages(hwQuery.data), [hwQuery.data])
  const labItems = useMemo(() => dedupePages(labQuery.data), [labQuery.data])
  const delHwItems = useMemo(() => dedupePages(delHwQuery.data), [delHwQuery.data])
  const delLabItems = useMemo(() => dedupePages(delLabQuery.data), [delLabQuery.data])

  // Пул удалённых работ: идёт первым, чтобы при склейке удалить-версия
  // победила встречу той же работы в общем списке «Все»
  const deletedItems = useMemo(() => {
    const out = []
    const seen = new Set()
    for (const it of [...delHwItems, ...delLabItems]) {
      if (it?.id == null || seen.has(it.id)) continue
      seen.add(it.id)
      out.push(it)
    }
    return out
  }, [delHwItems, delLabItems])

  // Предметы, найденные только в загруженных работах (в справочнике их нет)
  const extraSubjects = useMemo(() => {
    const seen = new Set(subjects.map((s) => s.name))
    const out = []
    const push = (list) =>
      (Array.isArray(list) ? list : []).forEach((it) => {
        if (it.name_spec && !seen.has(it.name_spec)) {
          seen.add(it.name_spec)
          out.push({ id: null, name: it.name_spec })
        }
      })
    push(hwItems)
    push(labItems)
    push(deletedItems)
    return out
  }, [subjects, hwItems, labItems, deletedItems])

  const allSubjects = useMemo(
    () => [...subjects, ...extraSubjects],
    [subjects, extraSubjects]
  )

  // Поиск подгружает все страницы в фоне (см. анализ: раньше поиск работал
  // только по уже загруженным шести работам)
  useEffect(() => {
    if (!search) return
    for (const q of [hwQuery, labQuery, delHwQuery, delLabQuery]) {
      if (q.hasNextPage && !q.isFetchingNextPage) q.fetchNextPage()
    }
  }, [search, hwQuery.hasNextPage, hwQuery.isFetchingNextPage, labQuery.hasNextPage, labQuery.isFetchingNextPage, delHwQuery.hasNextPage, delHwQuery.isFetchingNextPage, delLabQuery.hasNextPage, delLabQuery.isFetchingNextPage, hwQuery.data, labQuery.data, delHwQuery.data, delLabQuery.data]) // eslint-disable-line react-hooks/exhaustive-deps

  const items = useMemo(() => {
    const out = []
    const seen = new Set() // одна работа не показывается дважды (ДЗ и ЛР-списки)
    // Раскладка по бакетам:
    //  «Все»          — удалённые (из status=5) идут первыми и получают свой бакет,
    //                    остальное классифицирует hwBucket (вкл. автоединицу → просрочено);
    //  «Удалённые»    — основной список и так запрошен со status=5, все бакеты — deleted;
    //  прочие фильтры — удалённые не примешиваем, обычная классификация.
    const showDeleted = statusFilter === 'all' || statusFilter === 'deleted'
    const allDeleted = statusFilter === 'deleted'
    const push = (list, type, forceDeleted = false) => {
      for (const it of Array.isArray(list) ? list : []) {
        if (seen.has(it.id)) continue
        seen.add(it.id)
        out.push({ ...it, workType: type, bucket: forceDeleted || allDeleted ? 'deleted' : hwBucket(it) })
      }
    }
    // Удалённые (status=5) идут первыми — их версия работы приоритетна
    if (showDeleted) {
      if (typeFilter !== 'lab') push(delHwItems, 0, true)
      if (typeFilter !== 'hw') push(delLabItems, 1, true)
    }
    // при «Удалённые» в этих списках те же работы (ключ запроса совпадает) — склеятся
    if (typeFilter !== 'lab') push(hwItems, 0)
    if (typeFilter !== 'hw') push(labItems, 1)

    const q = normalize(search)
    return out
      .filter((it) => {
        if (subject !== 'all' && it.name_spec !== subject) return false
        if (!q) return true
        return (
          normalize(it.theme).includes(q) ||
          normalize(it.name_spec).includes(q) ||
          normalize(it.fio_teach).includes(q) ||
          normalize(it.comment).includes(q)
        )
      })
      // bucket уже проставлен в push(); map — страховка на будущее
      .map((it) => (it.bucket ? it : { ...it, bucket: hwBucket(it) }))
  }, [hwItems, labItems, delHwItems, delLabItems, typeFilter, search, subject, statusFilter])

  const totalLoaded =
    (typeFilter !== 'lab' ? hwItems.length : 0) +
    (typeFilter !== 'hw' ? labItems.length : 0) +
    (statusFilter === 'all' || statusFilter === 'deleted' ? deletedItems.length : 0)

  const loading = hwQuery.isLoading || labQuery.isLoading || delHwQuery.isLoading || delLabQuery.isLoading
  const error = hwQuery.isError || labQuery.isError
  const hasNext = hwQuery.hasNextPage || labQuery.hasNextPage || delHwQuery.hasNextPage || delLabQuery.hasNextPage
  const fetchingMore = hwQuery.isFetchingNextPage || labQuery.isFetchingNextPage || delHwQuery.isFetchingNextPage || delLabQuery.isFetchingNextPage

  const loadMore = () => {
    if (hwQuery.hasNextPage) hwQuery.fetchNextPage()
    if (labQuery.hasNextPage) labQuery.fetchNextPage()
    if (delHwQuery.hasNextPage) delHwQuery.fetchNextPage()
    if (delLabQuery.hasNextPage) delLabQuery.fetchNextPage()
  }

  // «Ещё» подгружается само, когда конец списка виден на экране
  const sentinelRef = useRef(null)
  useEffect(() => {
    const el = sentinelRef.current
    if (!el || !hasNext) return
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) loadMore()
      },
      { rootMargin: '400px' }
    )
    io.observe(el)
    return () => io.disconnect()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasNext, fetchingMore, typeFilter, statusFilter, specId])

  // Сортировка внутри bucket
  const sorted = useMemo(() => {
    const rank = Object.fromEntries(HW_BUCKETS.map((b, i) => [b, i]))
    return items
      .slice()
      .sort((a, b) => {
        if (rank[a.bucket] !== rank[b.bucket]) return rank[a.bucket] - rank[b.bucket]
        if (a.bucket === 'checked' || a.bucket === 'checking') {
          return String(b.homework_stud?.creation_time || '').localeCompare(String(a.homework_stud?.creation_time || ''))
        }
        return String(a.overdue_time || '').localeCompare(String(b.overdue_time || ''))
      })
  }, [items])

  const sections = useMemo(() => {
    if (statusFilter !== 'all') return null // плоский список конкретного статуса
    return HW_BUCKETS.map((b) => ({
      bucket: b,
      list: sorted.filter((it) => it.bucket === b),
    })).filter((s) => s.list.length > 0)
  }, [sorted, statusFilter])

  return (
    <main className="page">
      <h1 className="page__title">{t('hwTitle')}</h1>
      <p className="page__subtitle">
        {t('hwSubtitle')}
        {statusFilter === 'all' ? ` · ${t('hwSectionsHint')}` : ''}
      </p>

      {/* Прямой вход в режим сравнения — только когда обмен ДЗ включён в настройках */}
      {settings.takeHwEnabled && (
        <div className="mb-4">
          <button
            className="btn btn--ghost !py-2 !px-3 text-xs"
            onClick={() => navigate('/homework/compare')}
            title={t('cmpTitle')}
          >
            <ArrowLeftRight size={14} />
            {t('cmpTitle')}
          </button>
        </div>
      )}

      {/* Панель фильтров */}
      <div className="card mb-4 filters">
        <div className="flex flex-col gap-3">
          <SearchInput value={search} onChange={setSearch} placeholder={t('hwSearch')} />
          {search && (hwQuery.hasNextPage || labQuery.hasNextPage || delHwQuery.hasNextPage || delLabQuery.hasNextPage) && (
            <p className="text-xs text-muted -mt-1">{t('hwSearchLoading')}</p>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <span className="filter-label">{t('hwType')}</span>
            <Chip active={typeFilter === 'all'} onClick={() => setTypeFilter('all')}>{t('hwTypeAll')}</Chip>
            <Chip active={typeFilter === 'hw'} onClick={() => setTypeFilter('hw')}>
              <ClipboardList size={13} /> {t('hwTypeHw')}
            </Chip>
            <Chip active={typeFilter === 'lab'} onClick={() => setTypeFilter('lab')}>
              <FlaskConical size={13} /> {t('hwTypeLab')}
            </Chip>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="filter-label">{t('hwStatus')}</span>
            <Chip active={statusFilter === 'all'} onClick={() => setStatusFilter('all')}>{t('hwStatusAll')}</Chip>
            <Chip active={statusFilter === 'current'} onClick={() => setStatusFilter('current')}>{t('hwStatusCurrent')}</Chip>
            <Chip active={statusFilter === 'checking'} onClick={() => setStatusFilter('checking')}>{t('hwStatusChecking')}</Chip>
            <Chip active={statusFilter === 'checked'} onClick={() => setStatusFilter('checked')}>{t('hwStatusChecked')}</Chip>
            <Chip active={statusFilter === 'overdue'} onClick={() => setStatusFilter('overdue')}>{t('hwStatusOverdue')}</Chip>
            <Chip active={statusFilter === 'deleted'} onClick={() => setStatusFilter('deleted')} title={t('hwDeletedByTeach')}>
              <Trash2 size={13} /> {t('hwStatusDeleted')}
            </Chip>
          </div>

          {allSubjects.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <label
                htmlFor="hw-subject-select"
                className="filter-label"
              >
                {t('hwSubject')}
              </label>
              <select
                id="hw-subject-select"
                className="field !w-auto !max-w-full !py-1.5 text-sm"
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
              >
                <option value="all">{t('hwSubjectAll')}</option>
                {allSubjects.map((s) => (
                  <option key={s.name} value={s.name}>{s.name}</option>
                ))}
              </select>
            </div>
          )}
        </div>
      </div>

      {loading ? (
        <Spinner />
      ) : error ? (
        <Card><ErrorBox onRetry={() => { hwQuery.refetch(); labQuery.refetch() }} /></Card>
      ) : items.length === 0 ? (
        <Card>
          <Empty
            text={totalLoaded === 0 ? t('hwNoItems') : t('hwNotFound')}
            icon={SearchX}
          />
          {totalLoaded > 0 && <p className="text-center text-xs text-muted -mt-4 mb-2">{t('hwChangeFilters')}</p>}
        </Card>
      ) : (
        <>
          <div className="text-xs text-muted mb-2">
            {t('hwShown')} <b>{items.length}</b> {t('hwOfLoaded')} {totalLoaded}
          </div>

          {sections ? (
            // Режим «Все статусы»: секции в порядке —
            // просрочки → скоро сдавать → текущие → на проверке → проверено → удалённые
            sections.map((sec) => (
              <div key={sec.bucket} className="mb-5">
                <div className="flex items-center gap-2 mb-2">
                  <Tag kind={BUCKET_META[sec.bucket].tag}>{t(BUCKET_META[sec.bucket].sectionKey)}</Tag>
                  <span className="text-xs text-muted">{sec.list.length}</span>
                  <div className="flex-1" style={{ borderTop: '1px solid var(--border)' }} />
                </div>
                <div className={layoutClass}>
                  {sec.list.map((it) => (
                    <HomeworkItem key={`${it.workType}-${it.id}`} it={it} t={t} fmtShort={fmtShort} />
                  ))}
                </div>
              </div>
            ))
          ) : (
            <div className={layoutClass}>
              {sorted.map((it) => (
                <HomeworkItem key={`${it.workType}-${it.id}`} it={it} t={t} fmtShort={fmtShort} />
              ))}
            </div>
          )}

          {/* Автодогрузка: маркер в конце списка */}
          <div ref={sentinelRef} style={{ height: 1 }} />

          {hasNext && (
            <div className="flex justify-center mt-4">
              <button className="btn btn--ghost" onClick={loadMore} disabled={fetchingMore}>
                {fetchingMore ? t('hwLoading') : t('hwLoadMore')}
                <ChevronDown size={16} />
              </button>
            </div>
          )}
        </>
      )}
    </main>
  )
}

/**
 * Примечание со сворачиванием: длинный текст по умолчанию зажат до трёх
 * строк («изначально свёрнут»), кнопкой «Показать ещё» раскрывается целиком.
 * Короткий текст показывается как есть — без лишней кнопки.
 */
function CollapseNote({ label, text, t, tone, icon }) {
  const [open, setOpen] = useState(false)
  const [clippable, setClippable] = useState(false)
  const textRef = useRef(null)

  // Заранее «длину в строках» не узнать — меряем факт: контент выше трёх строк?
  // Меряем при АКТИВНОМ зажиме (свёрнутое состояние): scrollHeight — полная
  // высота контента, clientHeight — высота трёх строк. Без зажима они равны.
  const measure = () => {
    if (open) return // в раскрытом виде зажима нет, мерить нечего
    const el = textRef.current
    if (!el) return
    setClippable(el.scrollHeight > el.clientHeight + 2)
  }
  useEffect(() => {
    measure()
    // шрифты догружаются и окно меняет ширину — раскладка пересчитывается
    window.addEventListener('resize', measure)
    const tmr = setTimeout(measure, 350)
    return () => {
      window.removeEventListener('resize', measure)
      clearTimeout(tmr)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text])

  return (
    <div className={`hw-note ${tone === 'teacher' ? 'hw-note--teacher' : ''}`}>
      {icon}
      <div className="min-w-0 flex-1">
        <div
          ref={textRef}
          className={`hw-note__text ${!open ? 'is-clamped' : ''}`}
        >
          <b>{label}:</b> {text}
        </div>
        {clippable && (
          <button
            type="button"
            className="hw-note__toggle"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
          >
            {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
            {open ? t('hwShowLess') : t('hwShowMore')}
          </button>
        )}
      </div>
    </div>
  )
}

/**
 * Карточка одной работы — как на оригинальном сайте:
 * обложка задания, предмет, тема, преподаватель, сроки, файлы,
 * текст ответа, комментарии преподавателя, статус и оценка.
 */
function HomeworkItem({ it, t, fmtShort }) {
  const queryClient = useQueryClient()
  const { settings } = useSettings()
  const navigate = useNavigate()
  const compact = settings.compactHomework
  const [expanded, setExpanded] = useState(false)
  const [submitOpen, setSubmitOpen] = useState(false)
  const [takeOpen, setTakeOpen] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [msg, setMsg] = useState(null)
  const [dlBusy, setDlBusy] = useState(false) // идёт быстрое скачивание файла друга

  const isLab = it.workType === 1
  const hs = it.homework_stud
  const mark = hs?.mark

  // Куда ведёт «Взять у друга»: режим из настроек — окно здесь или страница сравнения
  const openTake = () =>
    settings.takeHwMode === 'compare'
      ? navigate(`/homework/compare?id=${it.id}`)
      : setTakeOpen(true)

  // Быстрое скачивание файла друга одним нажатием: сначала кеш списков,
  // собранный в этой вкладке (страницей сравнения), затем точечный поиск.
  // Нет сеанса или файла — открываем обычное окно: там вход и полная картина.
  const quickDownload = async () => {
    if (dlBusy) return
    if (!getGuest()) { openTake(); return }
    setDlBusy(true)
    try {
      const cached = getCachedGuestHw()
      const item = cached?.find((x) => x?.id === it.id) || (await findGuestHw(it.id, it.workType))
      const fp = item?.homework_stud?.file_path
      if (!fp) { openTake(); return }
      // сервер отдаёт файл с Content-Disposition — качаем скрытым iframe
      const f = document.createElement('iframe')
      f.style.display = 'none'
      f.src = fp
      document.body.appendChild(f)
      setTimeout(() => f.remove(), 20000)
    } catch {
      openTake() // окно само повторит поиск и покажет, что у друга
    } finally {
      setDlBusy(false)
    }
  }

  // Сколько дней прошло с дедлайна (0 — не просрочено)
  const left = daysUntil(it.overdue_time)
  const daysOverdue = left != null && left < 0 ? Math.abs(left) : 0
  const expiredTooLong = daysOverdue > OVERDUE_SUBMIT_LIMIT_DAYS

  // Автоединица — система сама поставила «1» за просрочку; это «Просрочено», не «Проверено»
  const isAutoOverdue = Boolean(hs?.auto_mark) && Number(hs?.mark) === 1
  const isDeleted = it.bucket === 'deleted'

  // «Выполнено с опозданием»: сдача позже дедлайна (сравнение дат, как isOverdue в оригинале)
  const isLateSubmit = Boolean(
    hs?.creation_time && it.overdue_time &&
    String(hs.creation_time).slice(0, 10) > String(it.overdue_time).slice(0, 10)
  )

  // Правила сдачи — повторяют helper.canUpload оригинала (статус «просрочено»/«текущее»):
  //  • нет сдачи («Текущее»/«Просрочено») → «Сдать работу»;
  //  • автоединица («Просрочено») → сдать можно повторно;
  //  • «Удалённые ДЗ» → сдать заново, даже если запись о сдаче осталась;
  //  • сдано и ещё на проверке → сдать нельзя (можно только удалить работу);
  //  • проверено и сдано вовремя → «Запрос на пересдачу» (−2 топгема);
  //  • проверено, но сдано с опозданием → только пометка «Выполнено с опозданием»;
  //  • просрочка больше 200 дней → кнопки сдачи нет.
  const canSubmit = (!hs || isAutoOverdue || isDeleted) && !expiredTooLong
  const canRetake = Boolean(hs) && mark != null && !isAutoOverdue && !isLateSubmit && !isDeleted
  const canDelete = Boolean(hs) && mark == null && !isAutoOverdue && !isDeleted

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['hw-list'] })
    queryClient.invalidateQueries({ queryKey: ['count-homework'] })
    queryClient.invalidateQueries({ queryKey: ['page-counters'] })
    queryClient.invalidateQueries({ queryKey: ['deadlines'] })
  }

  const deleteMutation = useMutation({
    // ВАЖНО: сервер ждёт id СДАННОЙ работы (homework_stud.id), а не задания —
    // с id задания отвечает 422 (проверено живьём)
    mutationFn: () => apiDeleteHomework(hs?.id ?? it.id),
    onSuccess: () => {
      setConfirmDelete(false)
      setMsg({ ok: true, text: t('hwDeleteOk') })
      invalidate()
    },
    onError: () => setMsg({ ok: false, text: t('hwDeleteFail') }),
  })

  const meta = BUCKET_META[it.bucket]
  const deadlineInfo =
    it.bucket === 'overdue'
      ? t('hwOverdueBy', { n: Math.abs(left) })
      : it.bucket === 'dueSoon'
        ? left === 0 ? t('hwDueToday') : t('hwDaysLeft', { n: left })
        : null

  // Комментарий преподавателя к выполненной работе приходит ОБЪЕКТОМ:
  // { text_comment, attachment, attachment_path, date_updated }.
  // Раньше String(obj) выводил «[object Object]» — теперь читаем поля по отдельности.
  const hcRaw = it.homework_comment
  const hc = hcRaw && typeof hcRaw === 'object' ? hcRaw : null
  const teacherComment = String((hc ? hc.text_comment : hcRaw) || '').trim()
  const teacherAttachPath = hc?.attachment_path || null
  const teacherAttachName = String(hc?.attachment || '').trim() || t('hwTeacherAttach')
  const taskComment = String(it.comment || '').trim()
  const myAnswer = String(hs?.stud_answer || '').trim()

  const typeTag = <Tag kind={isLab ? 'lab' : 'hw'}>{isLab ? t('hwTagLab') : t('hwTagHw')}</Tag>
  const statusTag = <Tag kind={meta.tag}>{t(meta.sectionKey)}</Tag>
  const grade = mark != null && (
    <span className="inline-flex items-center gap-1 text-xs">
      <span className={compact ? 'sr-only' : undefined}>{t('hwMark')}:</span>
      <MarkPill mark={mark} />
      {hs?.auto_mark && <span className="text-muted">({t('hwAutoMark')})</span>}
    </span>
  )

  return (
    <div
      className={compact ? 'hw-row' : 'card hw-card'}
      style={!compact && it.bucket === 'overdue' ? { borderColor: 'var(--danger-soft)' } : undefined}
    >
      {compact ? (
        <button
          type="button"
          className="hw-row__summary"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {typeTag}
          <span className="hw-row__title">
            <span className="font-semibold">{it.theme || it.name_spec}</span>
            {it.theme && <span className="text-xs text-muted">{it.name_spec}</span>}
          </span>
          <span className="hw-row__meta">
            <span className="hw-row__status">{statusTag}{grade}</span>
            {it.overdue_time && (
              <span className="hw-row__date">
                <Clock size={14} />{t('hwDeadline')} {fmtShort(it.overdue_time)}
              </span>
            )}
          </span>
          {expanded ? <ChevronUp size={18} /> : <ChevronDown size={18} />}
        </button>
      ) : (
        <div className="hw-card__cover">
          {it.cover_image ? (
            <img src={it.cover_image} alt="" loading="lazy" referrerPolicy="no-referrer" />
          ) : (
            <div className="hw-card__cover-fallback" style={{ color: isLab ? 'var(--accent)' : 'var(--info)' }}>
              {isLab ? <FlaskConical size={30} /> : <ClipboardList size={30} />}
            </div>
          )}
        </div>
      )}
      {(!compact || expanded) && (
        <div className="hw-card__body">
          {!compact && (
            <>
              <div className="flex flex-wrap items-center gap-1.5">
                {typeTag}
                {statusTag}
                {grade}
              </div>
              <div className="text-xs text-muted truncate">{it.name_spec}</div>
              <div className="font-semibold text-[15px] leading-snug">{it.theme}</div>
            </>
          )}
          <div className="flex items-center gap-1.5 text-xs text-muted truncate">
            <UserRound size={13} className="shrink-0" />
            <span className="truncate">{it.fio_teach}</span>
          </div>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
            {it.creation_time && (
              <span className="text-muted inline-flex items-center gap-1">
                <CalendarDays size={12} /> {t('hwIssued')}: {fmtShort(it.creation_time)}
              </span>
            )}
            {it.overdue_time && (!compact || deadlineInfo) && (
              <span
                className="inline-flex items-center gap-1"
                style={{ color: it.bucket === 'overdue' ? 'var(--danger)' : it.bucket === 'dueSoon' ? 'var(--warning)' : 'var(--text-muted)', fontWeight: 600 }}
              >
                <Clock size={12} />
                {compact ? deadlineInfo : (
                  <>
                    {t('hwDeadline')}: {fmtShort(it.overdue_time)}
                    {deadlineInfo && <span className="font-normal">· {deadlineInfo}</span>}
                  </>
                )}
              </span>
            )}
            {hs && (
              <span className="text-muted inline-flex items-center gap-1">
                <CheckCircle2 size={12} /> {t('hwSentAt')}: {fmtShort(hs.creation_time)}
              </span>
            )}
          </div>

          {(it.file_path || hs?.file_path || teacherAttachPath) && (
            <div className="flex flex-wrap gap-1.5">
              {it.file_path && (
                <a
                  className="hw-attach"
                  href={it.file_path}
                  target="_blank"
                  rel="noreferrer"
                  title={it.filename || t('hwAttachTask')}
                >
                  <FileText size={13} className="shrink-0" />
                  <span className="truncate" style={{ maxWidth: 200 }}>{it.filename || t('hwAttachTask')}</span>
                  <FileDown size={13} className="shrink-0" />
                </a>
              )}
              {hs?.file_path && (
                <a
                  className="hw-attach"
                  href={hs.file_path}
                  target="_blank"
                  rel="noreferrer"
                  title={hs.filename || t('hwAttachMy')}
                >
                  <FileUp size={13} className="shrink-0" />
                  <span className="truncate" style={{ maxWidth: 200 }}>{hs.filename || t('hwAttachMy')}</span>
                  <ExternalLink size={13} className="shrink-0" />
                </a>
              )}
              {teacherAttachPath && (
                <a
                  className="hw-attach"
                  href={teacherAttachPath}
                  target="_blank"
                  rel="noreferrer"
                  title={teacherAttachName}
                >
                  <MessageSquare size={13} className="shrink-0" />
                  <span className="truncate" style={{ maxWidth: 200 }}>{teacherAttachName}</span>
                  <ExternalLink size={13} className="shrink-0" />
                </a>
              )}
            </div>
          )}

          {myAnswer && (
            <div className="hw-note" title={myAnswer}>
              <span className="hw-note__text"><b>{t('hwMyAnswer')}:</b> {myAnswer}</span>
            </div>
          )}
          {/* Комментарий к заданию — по умолчанию свёрнут (до 3 строк),
              длинный текст раскрывается кнопкой «Показать ещё» */}
          {taskComment && <CollapseNote label={t('hwTaskComment')} text={taskComment} t={t} />}
          {/* Комментарий преподавателя к выполненной работе (текст + вложение) */}
          {teacherComment && (
            <CollapseNote
              label={t('hwTeacherComment')}
              text={teacherComment}
              t={t}
              tone="teacher"
              icon={<MessageSquare size={13} className="shrink-0" style={{ color: 'var(--accent)', marginTop: 2 }} />}
            />
          )}
          {isAutoOverdue && (
            <div className="hw-note" style={{ borderColor: 'var(--danger-soft)' }}>
              <TriangleAlert size={13} className="shrink-0" style={{ color: 'var(--danger)', marginTop: 2 }} />
              <span className="hw-note__text">
                <b>{t('hwMark')}: 1</b> — {t('hwAutoMarkExpired')}
              </span>
            </div>
          )}
          {isDeleted && (
            <div className="hw-note" style={{ borderColor: 'var(--danger-soft)' }}>
              <TriangleAlert size={13} className="shrink-0" style={{ color: 'var(--danger)', marginTop: 2 }} />
              <span className="hw-note__text">{t('hwRedoHint')}</span>
            </div>
          )}
          {/* Сдано позже дедлайна — как в оригинале («Done late»); пересдача такой работе недоступна */}
          {isLateSubmit && mark != null && (
            <div className="hw-note">
              <Clock size={13} className="shrink-0" style={{ color: 'var(--warning)', marginTop: 2 }} />
              <span className="hw-note__text">{t('hwDoneLate')}</span>
            </div>
          )}
          {/* Слишком старая просрочка (более 200 дней) — сервер её всё равно не примет */}
          {expiredTooLong && (isAutoOverdue || !hs) && (
            <div className="hw-note" style={{ borderColor: 'var(--danger-soft)' }}>
              <TriangleAlert size={13} className="shrink-0" style={{ color: 'var(--danger)', marginTop: 2 }} />
              <span className="hw-note__text">{t('hwTooOldSubmit')}</span>
            </div>
          )}

          {msg && (
            <div className={`error-box mt-1 !text-xs`} style={msg.ok ? { background: 'var(--success-soft)', color: 'var(--success)' } : undefined}>
              {msg.text}
            </div>
          )}

          {confirmDelete && (
            <div className="flex flex-wrap items-center gap-2 text-xs" style={{ background: 'var(--danger-soft)', borderRadius: 10, padding: '8px 12px' }}>
              <span style={{ color: 'var(--danger)', fontWeight: 600 }}>{t('hwDeleteConfirm')}</span>
              <button className="btn btn--primary !py-1.5 !px-3 text-xs" disabled={deleteMutation.isPending} onClick={() => deleteMutation.mutate()}>
                {deleteMutation.isPending ? t('hwSending') : t('hwDelete')}
              </button>
              <button className="btn btn--ghost !py-1.5 !px-3 text-xs" onClick={() => setConfirmDelete(false)}>
                {t('cancel')}
              </button>
            </div>
          )}

          {/* «Взять у друга» + быстрое скачивание файла друга. Кнопки скрыты,
              пока обмен ДЗ не включён в настройках (по умолчанию выключен). */}
          {(() => {
            const takeBtn = settings.takeHwEnabled && (
              <button className="btn btn--ghost !py-2 !px-3 text-xs" onClick={openTake} title={t('takeHwBtn')}>
                <Users size={14} />
                {t('takeHwBtn')}
              </button>
            )
            const dlBtn = settings.takeHwEnabled && (
              <button
                className="btn btn--ghost !py-2 !px-3 text-xs"
                onClick={quickDownload}
                disabled={dlBusy}
                title={t('takeHwQuickDlHint')}
              >
                <FileDown size={14} />
                {dlBusy ? '…' : t('takeHwQuickDl')}
              </button>
            )
            return (canSubmit || canRetake || canDelete) ? (
              <div className="flex flex-wrap items-center gap-2 mt-auto pt-2">
                {canSubmit && (
                  <button className="btn btn--primary !py-2 !px-3 text-xs" onClick={() => setSubmitOpen(true)} title={t('hwSubmit')}>
                    <UploadCloud size={14} />
                    {t('hwSubmit')}
                  </button>
                )}
                {/* «Запрос на пересдачу» (оригинальная кнопка request_resit):
                    открывает то же окно сдачи, сервер списывает −2 топгема */}
                {canRetake && (
                  <button className="btn btn--primary !py-2 !px-3 text-xs" onClick={() => setSubmitOpen(true)} title={t('hwRetake')}>
                    <RefreshCw size={14} />
                    {t('hwRetake')}
                    <span className="hw-retake-price">−2 <Gem size={11} /></span>
                  </button>
                )}
                {canDelete && (
                  <button className="btn btn--ghost !py-2 !px-3 text-xs" onClick={() => setConfirmDelete(true)} title={t('hwDelete')}>
                    <Trash2 size={14} />
                    {t('hwDelete')}
                  </button>
                )}
                {dlBtn}
                {takeBtn}
              </div>
            ) : (takeBtn || dlBtn) ? (
              <div className="flex flex-wrap items-center gap-2 mt-auto pt-2">
                {dlBtn}
                {takeBtn}
              </div>
            ) : null
          })()}
        </div>
      )}

      {submitOpen && (
        <SubmitModal
          hw={it}
          retake={canRetake}
          onClose={() => setSubmitOpen(false)}
          onDone={(m) => { if (m) setMsg(m); invalidate() }}
        />
      )}

      {takeOpen && (
        <TakeHwModal hw={it} onClose={() => setTakeOpen(false)} />
      )}
    </div>
  )
}

/**
 * Модальное окно сдачи работы — как в оригинальном журнале:
 * файл (drag&drop), текстовый ответ, затраченное время,
 * звёздная оценка «хватит ли знаний?», быстрые теги, комментарий.
 *
 * Формат запроса проверен живьём: id + file + answerText + spentTime «ЧЧ:ММ»
 * (старые spentTimeHour/spentTimeMin дают 500). Оценка — вторым запросом
 * /homework/evaluation/operations/save (FormData EvaluationHomeworkForm).
 */
const HW_MIN_TEXT = 5
const HW_MAX_TEXT = 500
const HW_BAD_EXT = ['txt', 'csv'] // как в оригинале: .txt и .csv запрещены

export function SubmitModal({ hw, retake = false, onClose, onDone }) {
  const { t } = useI18n()
  const { user } = useAuth()
  const isLab = hw?.workType === 1
  const [answer, setAnswer] = useState('')
  const [files, setFiles] = useState([])
  const [sendStatus, setSendStatus] = useState(null)
  const [hours, setHours] = useState(1)
  const [minutes, setMinutes] = useState(0)
  const [mark, setMark] = useState(0)
  const [tags, setTags] = useState([])
  const [wantComment, setWantComment] = useState(false)
  const [comment, setComment] = useState('')
  const [error, setError] = useState(null)
  const [dragOver, setDragOver] = useState(false)
  const fileRef = useRef(null)
  // Длинный текст → файл: формат (.docx по умолчанию / .md), созданный файл,
  // скрытие плашки-предложения и состояние сборки файла
  const [fmt, setFmt] = useState('docx')
  const [textFile, setTextFile] = useState(null)
  const [offerHidden, setOfferHidden] = useState(false)
  const [makeErr, setMakeErr] = useState(null)
  const [makingFile, setMakingFile] = useState(false)

  const evalTags = useQuery({
    queryKey: qk.hwEvalTags,
    queryFn: apiHomeworkEvalTags,
    staleTime: 30 * 60 * 1000,
    retry: 0,
  })

  const createMutation = useMutation({ mutationFn: apiSubmitHomework })
  const evalMutation = useMutation({ mutationFn: apiSaveHomeworkEvaluation })

  const busy = Boolean(sendStatus) || makingFile
  const addFiles = (selected) => {
    if (!selected?.length || busy) return
    const added = Array.from(selected)
    setError(null)
    setFiles((prev) => [...prev, ...added])
  }

  const onDrop = (e) => {
    e.preventDefault()
    setDragOver(false)
    addFiles(e.dataTransfer.files)
  }

  const toggleTag = (id) =>
    setTags((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))

  // Сбор файла из длинного текста: .docx через динамический import('docx')
  // (библиотека не попадает в основной бандл), .md — обычный UTF-8 файл.
  // Содержимое — ровно введённый текст: переносы строк сохраняются как есть,
  // никаких заголовков, шапки с ФИО, блоков кода и оформления.
  const makeTextFile = async () => {
    setMakeErr(null)
    setMakingFile(true)
    try {
      const text = answer
      let created
      if (fmt === 'md') {
        created = new File([text], 'hw.md', { type: 'text/markdown;charset=utf-8' })
      } else {
        const { Document, Packer, Paragraph, TextRun } = await import('docx')
        const paragraphs = text.split(/\r\n|\r|\n/).map((line) =>
          line
            ? new Paragraph({ children: [new TextRun({ text: line })] })
            : new Paragraph({}),
        )
        const doc = new Document({ sections: [{ children: paragraphs }] })
        // В браузере — toBlob (toBuffer из docx работает только в Node)
        const blob = await Packer.toBlob(doc)
        created = new File(
          [blob],
          'hw.docx',
          { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' },
        )
      }
      setTextFile(created)
    } catch {
      setMakeErr(t('hwFileCreateFail'))
    } finally {
      setMakingFile(false)
    }
  }

  const removeTextFile = () => {
    setTextFile(null)
    setMakeErr(null)
    setOfferHidden(false)
  }

  const onAnswerChange = (e) => {
    const v = e.target.value
    setAnswer(v)
    // Текст снова в пределах лимита — плашка-предложение возвращается
    if (v.trim().length <= HW_MAX_TEXT) setOfferHidden(false)
  }

  const textLen = answer.trim().length
  const longText = !textFile && textLen > HW_MAX_TEXT
  const textBad = !textFile && !files.length && textLen > 0 && textLen < HW_MIN_TEXT
  const attachments = textFile ? [textFile, ...files] : files
  const needsZip = attachments.length > 1
  const invalidType = (file) => HW_BAD_EXT.includes(file.name.split('.').pop().toLowerCase())
  const canSend = !busy && !files.some(invalidType) &&
    (textFile || (!longText && (files.length > 0 || textLen >= HW_MIN_TEXT)))

  const send = async () => {
    if (!canSend) return
    setError(null)
    setSendStatus(needsZip ? 'hwPacking' : 'hwSending')
    let attachment
    try {
      attachment = await homeworkAttachment(attachments)
    } catch {
      setError(t('hwZipFail'))
      setSendStatus(null)
      return
    }
    try {
      setSendStatus('hwSending')
      const spentTime = `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`
      const created = await createMutation.mutateAsync({
        id: hw.id,
        file: attachment,
        // Для файла из длинного текста — заглушка вместо полного текста
        answerText: textFile ? t(needsZip ? 'hwZipAnswer' : 'hwAnswerStub', { name: textFile.name }) : answer.trim(),
        spentTime,
      })
      // Оценка ДЗ — вторым шагом (как в оригинале), только если что-то выбрано
      const needEval = mark > 0 || tags.length > 0 || (wantComment && comment.trim())
      if (needEval && created?.id) {
        try {
          await evalMutation.mutateAsync({
            idDomZad: hw.id,
            idStud: user?.student_id,
            mark: mark || 0,
            comment: wantComment ? comment.trim() : '',
            tags,
          })
        } catch {
          onDone({ ok: false, text: t('hwEvalFail') })
          onClose()
          return
        }
      }
      // answer/hasFile — для оптимистичного обновления строки на странице сравнения
      onDone({ ok: true, text: t('hwSubmitOk'), answer: answer.trim(), hasFile: Boolean(attachment) })
      onClose()
    } catch (e) {
      // Коды ошибок сервера — как в оригинале (HomeworkError):
      // 3001 «недостаточно средств», 3002 «не удалось пересдать»,
      // 3003 «не удалось сохранить ДЗ», 3004 «не удалось сохранить файл»
      const raw = e?.payload
      const code = raw?.error?.code ?? raw?.code ?? (Array.isArray(raw) ? raw[0]?.code : undefined)
      const key =
        code === 3001 ? 'hwErrNotFunds' :
        code === 3002 ? 'hwErrUnableRetake' :
        code === 3003 ? 'hwErrUnableSave' :
        code === 3004 ? 'hwErrUnableUpload' : null
      setError(key ? t(key) : (e?.message || t('hwSubmitFail')))
    } finally {
      setSendStatus(null)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4" style={{ background: 'rgba(0,0,0,0.45)' }} onClick={busy ? undefined : onClose}>
      <div
        className="card modal-card w-full"
        style={{ maxWidth: 560 }}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={t('hwSubmitTitle')}
      >
        <div className="flex items-center justify-between mb-3">
          <h3 className="card__title !mb-0">
            {retake ? <RefreshCw size={18} /> : <FileUp size={18} />}
            {retake ? (isLab ? t('hwRetakeTitleLab') : t('hwRetakeTitle')) : t('hwSubmitTitle')}
          </h3>
          <button className="icon-btn" disabled={busy} onClick={onClose} aria-label={t('hwDecline')}>
            <X size={16} />
          </button>
        </div>
        <p className="text-xs text-muted mt-0 mb-3 truncate">{hw.theme} · {hw.name_spec}</p>

        {/* Пересдача: предупреждение о плате (как на карточке оригинала «−2 топгема») */}
        {retake && (
          <div className="hw-note mb-3" style={{ borderColor: 'var(--warning-soft)' }}>
            <Gem size={13} className="shrink-0" style={{ color: 'var(--warning)', marginTop: 2 }} />
            <span className="hw-note__text">{t('hwRetakePrice')}</span>
          </div>
        )}

        <div className="modal-scroll flex flex-col gap-3" inert={busy ? '' : undefined}>
          <div className="flex flex-col gap-2">
            <button
              type="button"
              className={`dropzone ${dragOver ? 'is-drag' : ''}`}
              onClick={() => fileRef.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
              onDragLeave={() => setDragOver(false)}
              onDrop={onDrop}
            >
              <CloudUpload size={24} />
              <span className="text-sm font-semibold">{t('hwDropFile')}</span>
              <span className="text-xs text-muted">{t('hwFileHint')}</span>
            </button>
            <input
              ref={fileRef}
              type="file"
              multiple
              className="sr-only"
              tabIndex={-1}
              onChange={(e) => {
                addFiles(e.target.files)
                e.target.value = ''
              }}
              aria-label={t('hwDropFile')}
            />
            {files.map((file, index) => (
              <div key={index} className="dropzone is-file">
                <FileUp size={18} className="shrink-0 text-muted" />
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-medium truncate" title={file.name}>{file.name}</div>
                  {invalidType(file) && (
                    <div className="text-xs" role="alert" style={{ color: 'var(--danger)' }}>{t('hwBadExt')}</div>
                  )}
                </div>
                <span className="text-xs text-muted shrink-0">{Math.ceil(file.size / 1024)} KB</span>
                <button
                  type="button"
                  className="icon-btn !w-8 !h-8"
                  onClick={() => {
                    setFiles((prev) => prev.filter((_, i) => i !== index))
                    setError(null)
                  }}
                  title={t('hwRemoveFile')}
                  aria-label={`${t('hwRemoveFile')} ${file.name}`}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
            {needsZip && (
              <div className="text-xs font-medium text-muted" role="status">
                {t('hwZipHint', { n: attachments.length })}
              </div>
            )}
          </div>

          {/* Текстовый ответ */}
          <div>
            <div className="flex items-center justify-between mb-1">
              <label htmlFor="hw-answer" className="text-sm text-muted">{t('hwAnswer')}</label>
              <span className={`text-xs ${longText ? 'font-bold' : 'text-muted'}`} style={longText ? { color: 'var(--danger)' } : undefined}>
                {textFile ? t('hwTextFileChars', { n: textLen }) : `${textLen} / ${HW_MAX_TEXT}`}
              </span>
            </div>

            {/* Файл из длинного текста создан: карточка + заблокированное поле */}
            {textFile ? (
              <div className="hw-textfile-card mb-2">
                <Paperclip size={16} className="shrink-0" style={{ color: 'var(--accent)' }} />
                <span className="text-sm font-semibold truncate flex-1 min-w-0">
                  {textFile.name} · {t('hwTextFileChars', { n: textLen })}
                </span>
                <button
                  type="button"
                  className="btn btn--ghost hw-offer-btn"
                  onClick={removeTextFile}
                >
                  {t('hwRemoveTextFile')}
                </button>
              </div>
            ) : longText && !offerHidden ? (
              /* Длинный текст: предложение отправить файлом (.docx / .md) */
              <div className="hw-offer mb-2">
                <span className="hw-offer__text">{t('hwLongTextOffer')}</span>
                <div className="hw-fmt-row" role="group" aria-label={t('hwLongTextOffer')}>
                  <button
                    type="button"
                    className={`hw-fmt-chip ${fmt === 'docx' ? 'is-active' : ''}`}
                    onClick={() => setFmt('docx')}
                    aria-pressed={fmt === 'docx'}
                  >
                    {t('hwFmtDocx')}
                  </button>
                  <button
                    type="button"
                    className={`hw-fmt-chip ${fmt === 'md' ? 'is-active' : ''}`}
                    onClick={() => setFmt('md')}
                    aria-pressed={fmt === 'md'}
                  >
                    {t('hwFmtMd')}
                  </button>
                </div>
                <div className="hw-offer__btns">
                  <button
                    type="button"
                    className="btn btn--primary hw-offer-btn"
                    disabled={makingFile}
                    onClick={makeTextFile}
                  >
                    <Paperclip size={15} />
                    {makingFile ? t('hwMakingFile') : t('hwAsFile')}
                  </button>
                  <button
                    type="button"
                    className="btn btn--ghost hw-offer-btn"
                    onClick={() => setOfferHidden(true)}
                  >
                    {t('hwCancel')}
                  </button>
                </div>
                {makeErr && (
                  <div className="text-xs font-semibold" style={{ color: 'var(--danger)' }}>{makeErr}</div>
                )}
              </div>
            ) : null}

            <textarea
              id="hw-answer"
              className="field"
              rows={3}
              value={answer}
              placeholder={t('hwAnswerPh')}
              disabled={!!textFile || makingFile}
              onChange={onAnswerChange}
            />
            {textFile && (
              <div className="text-xs mt-1 text-muted">{t('hwTextSentAsFile', { name: textFile.name })}</div>
            )}
            {!textFile && longText && offerHidden && (
              <div className="text-xs mt-1 font-semibold" style={{ color: 'var(--danger)' }}>
                {t('hwTooLong', { n: HW_MAX_TEXT })}
              </div>
            )}
            {textBad && (
              <div className="text-xs mt-1 font-semibold" style={{ color: 'var(--danger)' }}>
                {t('hwMinLen', { n: HW_MIN_TEXT })}
              </div>
            )}
          </div>

          {/* Затраченное время */}
          <div>
            <label htmlFor="hw-time-h" className="text-sm text-muted mb-1 block">{t('hwSpentTime')}</label>
            <div className="flex gap-2">
              <select
                id="hw-time-h"
                className="field"
                value={hours}
                onChange={(e) => setHours(Number(e.target.value))}
                aria-label="hours"
              >
                {Array.from({ length: 13 }, (_, i) => i).map((h) => (
                  <option key={h} value={h}>{h} h</option>
                ))}
              </select>
              <select
                className="field"
                value={minutes}
                onChange={(e) => setMinutes(Number(e.target.value))}
                aria-label="minutes"
              >
                {[0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55].map((m) => (
                  <option key={m} value={m}>{m} min</option>
                ))}
              </select>
            </div>
          </div>

          {/* Оценка ДЗ: звёзды + теги + комментарий (как на оригинале) */}
          <div className="pt-3" style={{ borderTop: '1px solid var(--border)' }}>
            <div className="text-sm font-semibold mb-1">{t('hwEvalTitle')}</div>
            <p className="text-xs text-muted mt-0 mb-2">{t('hwRateQuestion')}</p>
            <div className="flex items-center gap-1 mb-3" role="radiogroup" aria-label={t('hwRateQuestion')}>
              {[1, 2, 3, 4, 5].map((m) => (
                <button
                  key={m}
                  type="button"
                  className={`star-btn ${m <= mark ? 'is-on' : ''}`}
                  onClick={() => setMark(m)}
                  role="radio"
                  aria-checked={mark === m}
                  aria-label={`${m}`}
                >
                  <Star size={26} />
                </button>
              ))}
            </div>

            {Array.isArray(evalTags.data) && evalTags.data.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mb-3">
                {evalTags.data.map((tag) => (
                  <button
                    key={tag.id}
                    type="button"
                    className={`chip !py-1.5 !px-3 text-xs ${tags.includes(tag.id) ? 'is-active' : ''}`}
                    onClick={() => toggleTag(tag.id)}
                    aria-pressed={tags.includes(tag.id)}
                  >
                    {t(tag.translate_key)}
                  </button>
                ))}
              </div>
            )}

            <button
              type="button"
              className="flex items-center gap-2 text-sm font-semibold"
              onClick={() => setWantComment((v) => !v)}
              aria-expanded={wantComment}
              style={{ color: wantComment ? 'var(--accent)' : 'var(--text-muted)', background: 'none', border: 'none', padding: 0, cursor: 'pointer' }}
            >
              <span className={`switch switch--sm ${wantComment ? 'is-on' : ''}`} aria-hidden="true" />
              {t('hwWantComment')}
            </button>
            {wantComment && (
              <textarea
                className="field mt-2"
                rows={2}
                maxLength={HW_MAX_TEXT}
                value={comment}
                placeholder={t('hwCommentPh')}
                onChange={(e) => setComment(e.target.value)}
                aria-label={t('hwCommentPh')}
              />
            )}
          </div>

          {error && <div className="error-box">{error}</div>}
        </div>

        <div className="flex gap-2 justify-end pt-3 mt-1" style={{ borderTop: '1px solid var(--border)' }}>
          <button className="btn btn--ghost" disabled={busy} onClick={onClose}>
            {t('hwDecline')}
          </button>
          <button className="btn btn--primary" disabled={!canSend} onClick={send}>
            <UploadCloud size={15} />
            {t(sendStatus || 'hwSend')}
          </button>
        </div>
      </div>
    </div>
  )
}
