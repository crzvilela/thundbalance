import { currentUser, onUserChange, signOutUser } from '../firebase/session'
import { prefetchHandlers } from '../utils/prefetch'
import { initialsAvatar } from '../utils/avatar'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useState, useEffect, useRef } from 'react'
import { m, AnimatePresence } from 'framer-motion'
import { BsEnvelope } from 'react-icons/bs'
import { EditableText, EditableImage, useSectionSelection, SectionEditOverlay } from './editor/Editable'
import { SectionBackgroundImage, sectionBackgroundStyle } from './editor/SectionBackground'
import { useLandingContent, LandingContentProvider } from '../content/LandingContentContext'
import { useI18n } from '../i18n/I18nContext'
import LanguageSwitcher from './LanguageSwitcher'
import InboxBell, { UnreadBadge } from './InboxBell'
import { useUnreadCount, useUnreadPolling } from '../hooks/useUnreadCount'
import { useRoles } from '../roles/rolesContext'
import { useBottomNavVisible } from '../utils/clientArea'
import { ADMIN_EMAIL } from '../config'
import { useLandingMode } from '../siteMode/useSiteMode'
// Bundled white vector logo, inlined into the JS so it is there on the very
// first render: no network request, no wait for the API.
import logo from '../assets/images/thundbalance-logo.svg?inline'
import { resolveImageUrl } from '../api/landingPage'
import { navbarLogoStyle } from '../utils/navbarLogo'
import NavbarLogoFrame from './editor/NavbarLogoFrame'
import './Navbar.css'

const BUNDLED_LOGOS = ['/site-images/logo.png', '/site-images/logo.svg']

// True once `url` has finished loading, so an uploaded logo only replaces the
// bundled one when it is really available (the API can be asleep or the file
// gone) instead of leaving an empty gap.
function useImageReady(url) {
  const [loadedUrl, setLoadedUrl] = useState(null)
  useEffect(() => {
    if (!url) return undefined
    let cancelled = false
    const image = new Image()
    image.onload = () => { if (!cancelled) setLoadedUrl(url) }
    image.src = url
    return () => { cancelled = true; image.onload = null }
  }, [url])
  return Boolean(url) && loadedUrl === url
}

function PublicLogoFrame({ section, children }) {
  return (
    <div data-navbar-logo className="navbar-logo shrink-0 mix-blend-screen" style={navbarLogoStyle(section.logoLayout)}>
      {children}
    </div>
  )
}

function NavbarInner() {

  const navigate = useNavigate()
  const { pathname } = useLocation()

  const [signedUser, setUser] = useState(currentUser)
  const [profilePhoto, setProfilePhoto] = useState(() => currentUser()?.photoURL)

  useEffect(() => {
    const unsubscribe = onUserChange(signedIn => {
      setUser(signedIn)
      setProfilePhoto(signedIn?.photoURL)
    })
    const refreshPhoto = () => setProfilePhoto(currentUser()?.photoURL)
    window.addEventListener('profile-photo-updated', refreshPhoto)
    return () => {
      unsubscribe()
      window.removeEventListener('profile-photo-updated', refreshPhoto)
    }
  }, [])

  // A trainer has their own, smaller menu: nothing of the client area (sessions, packs, trial).
  // (the administrator can be a trainer too: they keep the whole menu and get the trainer panel added to it)
  const { isTrainer, isTrainerOnly, roles } = useRoles()
  // in the client area a phone has a bottom navigation: the top bar keeps only the logo, the language and the account
  const bottomNav = useBottomNavVisible()
  // where the panel lives is known only to the signed-in administrator (GET /me/roles): nobody else gets a link, not even a hidden one
  // The "Admin" button is always there for the administrator's account. Where the panel lives is known once /me/roles has answered; until then (or if that
  // request failed) the button goes to the old address, which takes the signed-in administrator to the panel as soon as the server confirms it (routes/UnknownOrAdmin.jsx).
  const isAdminAccount = roles?.is_admin === true || Boolean(ADMIN_EMAIL && signedUser && signedUser.email?.trim().toLowerCase() === ADMIN_EMAIL)
  const adminHref = roles?.is_admin && roles?.admin_path ? `/${roles.admin_path}` : (isAdminAccount ? '/admin' : '')

  const [openMenu, setOpenMenu] = useState(false)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const navRef = useRef(null)

  const { content } = useLandingContent()
  const { t } = useI18n()

  const { section, isEditMode, isSelected, onSectionClick, visible, theme } = useSectionSelection('navbar')

  // "modo sitio" (docs/SITE_MODE.md): in the landing mode the public menu has no Login, no Register and no "my area" (the editor still shows its labels)
  const hideAccount = useLandingMode() && !isEditMode
  const user = hideAccount ? null : signedUser

  // The inbox number: only for a signed-in visitor (never in the editor). One light request when the menu appears,
  // on every change of page and every minute while the browser tab is visible.
  const unread = useUnreadCount()
  useUnreadPolling(Boolean(user) && !isEditMode, pathname)

  const storedLogo = section.logoImage || ''
  const uploadedLogo = storedLogo && !BUNDLED_LOGOS.includes(storedLogo) ? resolveImageUrl(storedLogo) : null
  const showUploadedLogo = useImageReady(uploadedLogo)

  // Sections are now dynamic IDs, not fixed names, so the in-page anchor
  // links below need to look up whichever section instance currently has
  // that `type` (the first one, if the admin ever duplicates it) instead of
  // assuming a literal '#about' etc. id exists. Falls back to the old fixed
  // name if no such section exists (link just won't scroll anywhere, which
  // is harmless).
  const order = content.sectionOrder || []
  const findSectionIdByType = (type) => order.find((id) => content.sections[id]?.type === type)
  const aboutId = findSectionIdByType('about') || 'about'
  const servicesId = findSectionIdByType('services') || 'services'
  const pricingId = findSectionIdByType('pricing') || 'pricing'
  const contactId = findSectionIdByType('contact') || 'contact'

  const handleLogout = async () => {

    try {

      await signOutUser()

      navigate('/')

    } catch (error) {

      console.error('Sign out failed:', error)

    }

  }

  // Mobile menu: close on click/tap outside the whole navbar, or on Escape.
  // The mobile menu is a public-site-only affordance (the admin editor is
  // desktop-only), so this effect and the menu markup below are both
  // skipped entirely in edit mode.
  useEffect(() => {
    if (isEditMode || !mobileMenuOpen) return

    const handleClickOutside = (e) => {
      if (navRef.current && !navRef.current.contains(e.target)) {
        setMobileMenuOpen(false)
      }
    }

    const handleEscape = (e) => {
      if (e.key === 'Escape') setMobileMenuOpen(false)
    }

    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleEscape)

    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleEscape)
    }
  }, [isEditMode, mobileMenuOpen])

  if (!visible && !isEditMode) return null

  // The bundled SVG logo is already white and keeps its proportions at any
  // size; an uploaded bitmap keeps the old invert/crop treatment.
  const isVectorLogo = !showUploadedLogo || /\.svg(\?|$)/i.test(storedLogo)

  const LogoFrame = isEditMode ? NavbarLogoFrame : PublicLogoFrame

  const brandBlock = (
    <div className="flex items-center gap-2 sm:gap-3">
      <LogoFrame section={section}>
      <EditableImage
        path="sections.navbar.logoImage"
        defaultSrc={logo}
        srcOverride={showUploadedLogo ? undefined : logo}
        alt={section.showBrandText !== false ? '' : 'ThundBalance'}
        containerClassName="h-full w-full overflow-hidden"
        imageClassName={isVectorLogo ? 'h-full w-full object-contain' : 'h-full w-full object-cover object-[45%_50%] scale-[1.6] invert mix-blend-screen'}
        label="Navbar Logo"
        movable={false}
      />
      </LogoFrame>
      {section.showBrandText !== false && (
        <EditableText
          as="span"
          path="sections.navbar.brand"
          styleObj="sections.navbar.brandStyle"
          label="Navbar Brand"
          fallback="THUNDBALANCE"
          className="text-lg sm:text-2xl tracking-[2px] sm:tracking-[4px] font-bold"
        />
      )}
    </div>
  )

  const guestLinks = [
    { href: `#${aboutId}`, labelPath: 'about', label: t('nav_about') },
    { href: `#${servicesId}`, labelPath: 'services', label: t('nav_services') },
    { href: `#${pricingId}`, labelPath: 'pricing', label: t('nav_pricing') },
    { href: `#${contactId}`, labelPath: 'contact', label: t('nav_contact') }
  ]

  const userLinks = isTrainerOnly ? [
    { to: '/', labelPath: 'home', label: t('nav_home') },
    { to: '/profile', labelPath: 'profile', label: t('nav_profile') },
    { to: '/trainer', label: t('trainer.menuLabel') },
    { to: '/training-tips', label: t('training_tips_title') }
  ] : [
    { to: '/', labelPath: 'home', label: t('nav_home') },
    { to: '/dashboard', labelPath: 'dashboard', label: t('nav_dashboard') },
    { to: '/profile', labelPath: 'profile', label: t('nav_profile') },
    { to: '/my-sessions', labelPath: 'sessions', label: t('nav_sessions') },
    { to: '/training-tips', label: t('training_tips_title') },
    ...(isTrainer ? [{ to: '/trainer', label: t('trainer.menuLabel') }] : []),
    ...(adminHref ? [{ to: adminHref, label: 'Admin' }] : [])
  ]

  const activeLinks = !user ? guestLinks : userLinks

  // Links mix in-page anchors (href, scroll to a homepage section) and real
  // routes (to, e.g. the About Us page) in the same list, so render each
  // one with the right tag instead of assuming the whole list is one kind.
  const navLabel = link => link.labelPath
    ? <EditableText as="span" path={`sections.navbar.labels.${link.labelPath}`} label={`Navbar ${link.label}`} />
    : link.label
  const renderNavLink = (link, onLinkClick, className = 'hover:text-gray-400 transition duration-300') => (
    link.href ? (
      <a href={link.href} onClick={onLinkClick} className={className}>
        {navLabel(link)}
      </a>
    ) : (
      <Link to={link.to} onClick={onLinkClick} className={className}>
        {navLabel(link)}
      </Link>
    )
  )

  return (
    <nav
      ref={navRef}
      onClick={onSectionClick}
      className={`${isEditMode ? 'absolute' : 'fixed'} top-0 left-0 w-full z-50 px-3 sm:px-6 pt-[max(1rem,env(safe-area-inset-top))] sm:pt-6 ${!visible ? 'opacity-40' : ''}`}
    >

      <div
        className="relative isolate z-10 max-w-7xl mx-auto backdrop-blur-md bg-black/40 border border-white/10 rounded-2xl px-4 sm:px-6 md:px-8 py-3 sm:py-4 md:py-5 flex justify-between items-center"
        style={sectionBackgroundStyle(section.background)}
      >

        <SectionEditOverlay isEditMode={isEditMode} isSelected={isSelected} hidden={!visible} label="Navbar" />
        <SectionBackgroundImage background={section.background} wrapperClassName="rounded-2xl" />

        {isEditMode ? (
          brandBlock
        ) : (
          <Link
            to="/"
            className="inline-flex items-center min-h-[44px] hover:text-gray-400 transition duration-300"
          >
            {brandBlock}
          </Link>
        )}

        <div className="flex items-center gap-3 sm:gap-4 lg:gap-10">

          <ul className="hidden lg:flex gap-8 text-sm uppercase tracking-wider" style={{ fontFamily: theme.typography.accentFont }}>
            {activeLinks.map((link) => (
              <li key={link.href || link.to}>
                {renderNavLink(link)}
              </li>
            ))}
          </ul>

          {/* Hamburger — public site only, hidden from md up (desktop nav takes over) */}
          {!isEditMode && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                setMobileMenuOpen((v) => !v)
              }}
              aria-label={mobileMenuOpen ? t('nav_aria_close_menu') : t('nav_aria_open_menu')}
              aria-expanded={mobileMenuOpen}
              className={`relative order-last lg:hidden ${bottomNav ? 'max-md:hidden' : ''} w-11 h-11 flex items-center justify-center rounded-lg hover:bg-white/10 transition shrink-0`}
            >
              {user && unread > 0 && <span aria-hidden="true" className="absolute right-1 top-1 h-2.5 w-2.5 rounded-full bg-emerald-400" />}
              <div className="w-6 h-5 relative flex flex-col justify-between">
                <m.span
                  animate={mobileMenuOpen ? { rotate: 45, y: 8.5 } : { rotate: 0, y: 0 }}
                  transition={{ duration: 0.2 }}
                  className="block h-0.5 w-full bg-white rounded-full origin-center"
                />
                <m.span
                  animate={mobileMenuOpen ? { opacity: 0 } : { opacity: 1 }}
                  transition={{ duration: 0.15 }}
                  className="block h-0.5 w-full bg-white rounded-full"
                />
                <m.span
                  animate={mobileMenuOpen ? { rotate: -45, y: -8.5 } : { rotate: 0, y: 0 }}
                  transition={{ duration: 0.2 }}
                  className="block h-0.5 w-full bg-white rounded-full origin-center"
                />
              </div>
            </button>
          )}

          {!isEditMode && <LanguageSwitcher className={bottomNav ? 'block lg:block' : 'hidden lg:block'} />}

          {user && !isEditMode && (
            <div className="hidden lg:block">
              <InboxBell unread={unread} />
            </div>
          )}

          {hideAccount ? null : !user ? (

            <div className="flex items-center gap-1.5 sm:gap-4" style={{ fontFamily: theme.typography.accentFont }}>

              <Link
                to="/login"
                {...prefetchHandlers('login')}
                className="inline-flex items-center whitespace-nowrap min-h-[44px] hover:text-gray-400 transition duration-300 uppercase text-xs md:text-sm px-2"
              >
                <EditableText as="span" path="sections.navbar.labels.login" label="Navbar Login" />
              </Link>

              <Link
                to="/register"
                {...prefetchHandlers('register')}
                className="hidden lg:inline-flex items-center min-h-[44px] border border-white/20 px-2.5 sm:px-3 md:px-4 py-2.5 rounded-lg hover:bg-white hover:text-black transition duration-300 uppercase text-xs md:text-sm whitespace-nowrap"
              >
                <EditableText as="span" path="sections.navbar.labels.register" label="Navbar Register" />
              </Link>

            </div>

          ) : (

            <div className="relative">

              <img
                src={profilePhoto || initialsAvatar(user.displayName)}
                alt={t('a11y_profile_photo')}
                referrerPolicy="no-referrer"
                onError={event => {
                  const fallback = initialsAvatar(user.displayName)
                  if (event.currentTarget.src !== fallback) event.currentTarget.src = fallback
                }}
                onClick={() => setOpenMenu(!openMenu)}
                className="w-11 h-11 sm:w-12 sm:h-12 rounded-full cursor-pointer border border-white/20 hover:scale-105 transition duration-300"
              />

              {openMenu && (

                <div className="absolute right-0 mt-4 w-56 bg-black border border-white/10 rounded-xl overflow-hidden">

                  <div className="p-4 border-b border-white/10">

                    <p className="font-semibold">
                      {user.displayName}
                    </p>

                    <p className="text-xs text-gray-400 truncate">
                      {user.email}
                    </p>

                  </div>

                  {!isTrainerOnly && (
                    <Link
                      to="/dashboard"
                      className="block px-4 py-3 hover:bg-white/10 transition duration-300"
                    >
                      {t('nav_dashboard')}
                    </Link>
                  )}

                  <Link
                    to="/profile"
                    onClick={() => setOpenMenu(false)}
                    className="block px-4 py-3 hover:bg-white/10 transition duration-300"
                  >
                    {t('nav_profile')}
                  </Link>

                  {isTrainer && (
                    <Link
                      to="/trainer"
                      onClick={() => setOpenMenu(false)}
                      className="block px-4 py-3 hover:bg-white/10 transition duration-300"
                    >
                      {t('trainer.menuLabel')}
                    </Link>
                  )}
                  {!isTrainerOnly && (
                    <Link
                      to="/my-sessions"
                      className="block px-4 py-3 hover:bg-white/10 transition duration-300"
                    >
                      {t('nav_my_sessions')}
                    </Link>
                  )}

                  <Link
                    to="/training-tips"
                    onClick={() => setOpenMenu(false)}
                    className="block px-4 py-3 hover:bg-white/10 transition duration-300"
                  >
                    {t('training_tips_title')}
                  </Link>

                  {adminHref && (
                    <Link
                      to={adminHref}
                      onClick={() => setOpenMenu(false)}
                      className="block px-4 py-3 text-emerald-400 hover:bg-white/10 transition duration-300"
                    >
                      Admin
                    </Link>
                  )}

                  <button
                    onClick={handleLogout}
                    className="w-full text-left px-4 py-3 text-red-400 hover:bg-red-500 hover:text-white transition duration-300"
                  >
                    {t('nav_logout')}
                  </button>

                </div>

              )}

            </div>

          )}

        </div>

      </div>

      {/* Mobile dropdown menu — public site only, below md */}
      {!isEditMode && (
        <AnimatePresence>
          {mobileMenuOpen && (
            <m.div
              initial={{ opacity: 0, y: -12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              transition={{ duration: 0.2 }}
              className="lg:hidden relative z-10 max-w-7xl mx-auto mt-3 backdrop-blur-md bg-black/80 border border-white/10 rounded-2xl overflow-y-auto overscroll-contain max-h-[calc(100dvh-6.5rem)]"
            >
              <ul className="flex flex-col divide-y divide-white/10 text-sm uppercase tracking-wider" style={{ fontFamily: theme.typography.accentFont }}>
                {activeLinks.map((link) => (
                  <li key={link.href || link.to}>
                    {renderNavLink(link, () => setMobileMenuOpen(false), 'block px-6 py-4 hover:bg-white/10 transition duration-200')}
                  </li>
                ))}
                {!user && !hideAccount && (
                  <li>
                    <Link
                      to="/register"
                      {...prefetchHandlers('register')}
                      onClick={() => setMobileMenuOpen(false)}
                      className="flex min-h-[44px] items-center px-6 py-4 hover:bg-white/10 transition duration-200"
                    >
                      <EditableText as="span" path="sections.navbar.labels.register" label="Navbar Register" />
                    </Link>
                  </li>
                )}
                {user && (
                  <li>
                    <Link
                      to="/messages"
                      onClick={() => setMobileMenuOpen(false)}
                      aria-label={unread > 0 ? t('in_aria_bell', { n: unread }) : t('in_aria_bell_zero')}
                      className="flex items-center gap-3 px-6 py-4 hover:bg-white/10 transition duration-200"
                    >
                      <BsEnvelope className="h-5 w-5" aria-hidden="true" />
                      <span>{t('in_menu_label')}</span>
                      <UnreadBadge count={unread} />
                    </Link>
                  </li>
                )}
              </ul>

              <div className="px-6 py-4 border-t border-white/10 flex items-center justify-between">
                <span className="text-xs text-hint uppercase tracking-wider">
                  {t('language_switcher_aria')}
                </span>
                <LanguageSwitcher />
              </div>
            </m.div>
          )}
        </AnimatePresence>
      )}

    </nav>
  )
}

// Shown while the page is held back for its real content and fonts. Normal
// loads finish well before EARLY_NAVBAR_MS and go straight to the final menu, so
// it never changes size. Only a slow start (the server waking up) shows this
// menu early, so the visitor still sees the logo instead of a blank page.
const EARLY_NAVBAR_MS = 1500

export function WaitingNavbar() {
  const [late, setLate] = useState(false)
  useEffect(() => {
    const timer = window.setTimeout(() => setLate(true), EARLY_NAVBAR_MS)
    return () => window.clearTimeout(timer)
  }, [])
  return late ? <NavbarInner /> : null
}

// The navbar is shared by every page and its settings are saved once for the
// whole site. Pages that don't wrap themselves in a content provider (login,
// dashboard, profile...) get one here so they show the same published navbar.
function Navbar() {
  const { hasProvider } = useLandingContent()
  if (hasProvider) return <NavbarInner />
  return (
    <LandingContentProvider mode="view" version="published" placeholder={<WaitingNavbar />}>
      <NavbarInner />
    </LandingContentProvider>
  )
}

export default Navbar
