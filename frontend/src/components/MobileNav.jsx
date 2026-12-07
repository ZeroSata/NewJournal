import React, { useEffect, useRef, useState } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { LogOut, MoreHorizontal, Settings as SettingsIcon, X } from 'lucide-react'
import { useAuth } from '../auth/AuthContext'
import { useI18n } from '../i18n/I18nContext'
import { useSettings } from '../settings/SettingsContext'
import { useNavBadges } from '../hooks/useNavBadges'
import { NAV_ITEMS, SETTINGS_NAV } from './navItems'

/**
 * Нижняя навигация — мобильный режим «Нижняя панель» (Настройки → «Меню на телефоне»).
 *
 *  • Первые 4 видимых раздела — равные кнопки-табы; остальные + «Настройки» —
 *    в нижней шторке «Ещё» (там же выход).
 *  • Короткие подписи (SHORT_LABEL): полный «ДЗ и лабораторные» на кнопке
 *    шириной ~70px обрезался — теперь «ДЗ и ЛР».
 *  • Скрытые в настройках пункты (hiddenNav) исключены и из табов, и из шторки.
 *  • Шторка: закрытие по тапу на затемнение, Esc, крестику и при переходе
 *    на другую страницу; прокрутка только внутри шторки (menu-lock на body).
 *  • aria-current на активном табе ставит сам NavLink (react-router).
 */
// Короткие подписи нижней панели: остальные labelKey уже короткие
const SHORT_LABEL = { homework: 'navHomeworkShort' }

const BOTTOM_TABS = 4

// Приоритет табов нижней панели: как в задании — Главная, Расписание,
// ДЗ и ЛР, Оценки. Скрытые пользователем (hiddenNav) пропускаются, а если
// приоритетных видимых меньше четырёх — добираем первыми из остальных.
const TAB_PRIORITY = ['home', 'schedule', 'homework', 'grades']

function Badge({ value }) {
  if (value == null) return null
  return <span className="mnav__badge">{value > 99 ? '99+' : value}</span>
}

export default function MobileNav() {
  const { t } = useI18n()
  const { user, logout } = useAuth()
  const { hiddenNav } = useSettings()
  const navigate = useNavigate()
  const { badge, dueToday } = useNavBadges()
  const [moreOpen, setMoreOpen] = useState(false)
  const location = useLocation()
  const moreBtnRef = useRef(null)

  const items = NAV_ITEMS.filter((it) => !hiddenNav.includes(it.id))
  const priority = TAB_PRIORITY
    .map((id) => items.find((it) => it.id === id))
    .filter(Boolean)
  const others = items.filter((it) => !TAB_PRIORITY.includes(it.id))
  const tabs = [...priority, ...others].slice(0, BOTTOM_TABS)
  const tabIds = new Set(tabs.map((it) => it.id))
  const rest = items.filter((it) => !tabIds.has(it.id))

  // Переход на другую страницу закрывает шторку (без возврата фокуса)
  useEffect(() => { setMoreOpen(false) }, [location.pathname])

  // Esc закрывает шторку и возвращает фокус на кнопку «Ещё»
  useEffect(() => {
    if (!moreOpen) return
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setMoreOpen(false)
        moreBtnRef.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [moreOpen])

  // Прокрутка страницы под шторкой заблокирована; снятие блокировки — при размонтировании
  useEffect(() => {
    document.body.classList.toggle('menu-lock', moreOpen)
    return () => document.body.classList.remove('menu-lock')
  }, [moreOpen])

  const handleLogout = () => {
    setMoreOpen(false)
    logout()
    navigate('/login')
  }

  const tabBtn = (it) => {
    const Icon = typeof it.icon === 'string' ? SettingsIcon : it.icon
    const labelKey = SHORT_LABEL[it.id] || it.labelKey
    return (
      <NavLink
        key={it.id}
        to={it.to}
        end={it.end}
        className={({ isActive }) => `mnav__btn ${isActive ? 'is-active' : ''}`}
        aria-label={t(labelKey)}
      >
        <span className="mnav__icon">
          <Icon size={21} />
          {it.id === 'homework' && dueToday > 0 && (
            <span className="mnav__dot" title={t('dashDueToday')} />
          )}
        </span>
        <span className="mnav__label">{t(labelKey)}</span>
        <Badge value={badge(it.id)} />
      </NavLink>
    )
  }

  const sheetRow = (it) => {
    const Icon = typeof it.icon === 'string' ? SettingsIcon : it.icon
    const b = badge(it.id)
    return (
      <NavLink
        key={it.id}
        to={it.to}
        end={it.end}
        className={({ isActive }) => `mnav-sheet__row ${isActive ? 'is-active' : ''}`}
      >
        <Icon size={19} />
        <span className="flex-1 min-w-0 truncate">{t(it.labelKey)}</span>
        {it.id === 'homework' && dueToday > 0 && (
          <span className="sidebar__due-dot" title={t('dashDueToday')} />
        )}
        {b != null && <span className="sidebar__badge">{b}</span>}
      </NavLink>
    )
  }

  return (
    <>
      <nav className="mnav" aria-label={t('navAllSections')}>
        {tabs.map(tabBtn)}
        <button
          type="button"
          ref={moreBtnRef}
          className={`mnav__btn ${moreOpen ? 'is-active' : ''}`}
          onClick={() => setMoreOpen(true)}
          aria-haspopup="dialog"
          aria-expanded={moreOpen}
        >
          <span className="mnav__icon"><MoreHorizontal size={21} /></span>
          <span className="mnav__label">{t('navMore')}</span>
        </button>
      </nav>

      {moreOpen && (
        <>
          <div className="mnav-overlay" onClick={() => setMoreOpen(false)} aria-hidden="true" />
          <div className="mnav-sheet" role="dialog" aria-modal="true" aria-label={t('navAllSections')}>
            <div className="mnav-sheet__head">
              <span className="mnav-sheet__title">{t('navAllSections')}</span>
              <button
                type="button"
                className="icon-btn"
                onClick={() => {
                  setMoreOpen(false)
                  moreBtnRef.current?.focus()
                }}
                aria-label={t('menuClose')}
                autoFocus
              >
                <X size={18} />
              </button>
            </div>
            <div className="mnav-sheet__rows">
              {rest.map(sheetRow)}
              {sheetRow(SETTINGS_NAV)}
            </div>
            <div className="mnav-sheet__footer">
              {user?.photo ? (
                <img className="sidebar__avatar" src={user.photo} alt="" referrerPolicy="no-referrer" />
              ) : (
                <div className="sidebar__avatar" />
              )}
              <div className="min-w-0 flex-1">
                <div className="font-semibold text-sm truncate">{user?.full_name}</div>
                <div className="text-xs text-muted truncate">{user?.group_name}</div>
              </div>
              <button className="icon-btn" title={t('logout')} aria-label={t('logout')} onClick={handleLogout}>
                <LogOut size={17} />
              </button>
            </div>
          </div>
        </>
      )}
    </>
  )
}
