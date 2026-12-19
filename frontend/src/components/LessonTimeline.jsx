import React from 'react'
import { useI18n } from '../i18n/I18nContext'
import '../styles/lessonTimeline.css'

const mins = (hhmm) => {
  const [h, m] = String(hhmm || '00:00').split(':').map(Number)
  return (h || 0) * 60 + (m || 0)
}

export default function LessonTimeline({ list, nowMinutes }) {
  const { t } = useI18n()
  const withStatus = nowMinutes != null
  return (
    <ol className="lesson-timeline">
      {list.map((l, i) => {
        const start = mins(l.started_at)
        const end = mins(l.finished_at)
        // статусы считаем только для сегодняшних пар — у завтрашних они бессмысленны
        const isNow = withStatus && start <= nowMinutes && nowMinutes < end
        const isOver = withStatus && !isNow && end <= nowMinutes
        return (
          <li key={i} className={isNow ? 'is-now' : isOver ? 'is-over' : ''}>
            <div className="lesson-timeline__time">
              <time>{l.started_at}</time>
              <time>{l.finished_at}</time>
            </div>
            <span className="lesson-timeline__number">{l.lesson}</span>
            <div className="min-w-0">
              <div className="font-semibold text-sm">{l.subject_name}</div>
              <div className="text-xs text-muted">{[l.room_name, l.teacher_name].filter(Boolean).join(' · ')}</div>
            </div>
            {isNow ? (
              <span className="tag tag--current">{t('dashNow')}</span>
            ) : isOver ? (
              <span className="tag">{t('dashFinished')}</span>
            ) : null}
          </li>
        )
      })}
    </ol>
  )
}
