
import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router'
import './PublicLayout.css'

function PublicLayout() {
  const [menuOpen, setMenuOpen] = useState(false)
  const [desktopMoreOpen, setDesktopMoreOpen] = useState(false)
  const [mobileMoreOpen, setMobileMoreOpen] = useState(false)

  const headerRef = useRef<HTMLElement>(null)
  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const desktopMoreButtonRef = useRef<HTMLButtonElement>(null)
  const mobileMoreButtonRef = useRef<HTMLButtonElement>(null)

  const location = useLocation()

  const moreLinks = [
    { label: 'Leadership', to: '/leadership' },
    { label: 'Gallery', to: '/gallery' },
    { label: 'Opportunities', to: '/opportunities' },
    { label: 'Contact', to: '/contact' },
  ]

  const moreActive = moreLinks.some(
    (link) =>
      location.pathname === link.to ||
      location.pathname.startsWith(`${link.to}/`)
  )

  const closeMenu = (restoreFocus = false) => {
    setMenuOpen(false)
    setMobileMoreOpen(false)
    setDesktopMoreOpen(false)

    if (restoreFocus) {
      requestAnimationFrame(() => {
        menuButtonRef.current?.focus()
      })
    }
  }

  useEffect(() => {
    setMenuOpen(false)
    setMobileMoreOpen(false)
    setDesktopMoreOpen(false)
  }, [location.pathname])

  useEffect(() => {
    if (!menuOpen && !desktopMoreOpen) return

    const handleClickOutside = (event: MouseEvent) => {
      if (
        headerRef.current &&
        !headerRef.current.contains(event.target as Node)
      ) {
        setMenuOpen(false)
        setMobileMoreOpen(false)
        setDesktopMoreOpen(false)
      }
    }

    const handleEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return

      event.preventDefault()

      if (mobileMoreOpen) {
        setMobileMoreOpen(false)
        mobileMoreButtonRef.current?.focus()
        return
      }

      if (desktopMoreOpen) {
        setDesktopMoreOpen(false)
        desktopMoreButtonRef.current?.focus()
        return
      }

      if (menuOpen) {
        closeMenu(true)
      }
    }

    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleEscape)

    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleEscape)
    }
  }, [menuOpen, desktopMoreOpen, mobileMoreOpen])

  return (
    <div className="public-layout">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <header ref={headerRef} className="site-header">
        <div className="header-container">
          {/* Association logo */}
          <Link
            to="/"
            className="site-brand"
            aria-label="JKUAT-SSSSA home"
            onClick={() => closeMenu()}
          >
            <img
              src="/images/jkuat-ssssa_logo.jpg"
              alt="JKUAT-SSSSA"
              className="brand-logo"
            />
          </Link>

          {/* Desktop navigation */}
          <nav className="main-navigation" aria-label="Main navigation">
            <NavLink to="/" end>
              Home
            </NavLink>

            <NavLink to="/about">
              About
            </NavLink>

            <NavLink to="/events">
              Events
            </NavLink>

            <NavLink to="/news">
              News
            </NavLink>

            <NavLink to="/membership">
              Membership
            </NavLink>

            <div className="navigation-dropdown">
              <button
                ref={desktopMoreButtonRef}
                type="button"
                className={`navigation-dropdown-toggle${
                  moreActive ? ' active' : ''
                }`}
                aria-expanded={desktopMoreOpen}
                aria-controls="desktop-more-navigation"
                onClick={() =>
                  setDesktopMoreOpen((current) => !current)
                }
              >
                More
                <span aria-hidden="true">
                  {desktopMoreOpen ? '▴' : '▾'}
                </span>
              </button>

              {desktopMoreOpen && (
                <div
                  id="desktop-more-navigation"
                  className="navigation-dropdown-menu"
                >
                  {moreLinks.map((link) => (
                    <NavLink key={link.to} to={link.to}>
                      {link.label}
                    </NavLink>
                  ))}
                </div>
              )}
            </div>
          </nav>

          {/* Desktop account actions */}
          <div className="header-actions">
            <Link to="/login" className="login-link">
              Login
            </Link>

            <Link to="/apply" className="apply-button">
              Join Us
            </Link>
          </div>

          {/* Mobile menu toggle */}
          <button
            ref={menuButtonRef}
            type="button"
            className={`menu-toggle${menuOpen ? ' is-open' : ''}`}
            aria-label={
              menuOpen ? 'Close navigation menu' : 'Open navigation menu'
            }
            aria-expanded={menuOpen}
            aria-controls="mobile-navigation"
            onClick={() => setMenuOpen((current) => !current)}
          >
            <span aria-hidden="true" />
            <span aria-hidden="true" />
            <span aria-hidden="true" />
          </button>
        </div>

        {/* Mobile navigation */}
        <div
          id="mobile-navigation"
          className={`mobile-navigation${menuOpen ? ' is-open' : ''}`}
          aria-hidden={!menuOpen}
          inert={!menuOpen}
        >
          <div className="container mobile-navigation-content">
            <nav aria-label="Mobile navigation">
              <NavLink to="/" end onClick={() => closeMenu()}>
                Home
              </NavLink>

              <NavLink to="/about" onClick={() => closeMenu()}>
                About
              </NavLink>

              <NavLink to="/events" onClick={() => closeMenu()}>
                Events
              </NavLink>

              <NavLink to="/news" onClick={() => closeMenu()}>
                News
              </NavLink>

              <NavLink to="/membership" onClick={() => closeMenu()}>
                Membership
              </NavLink>

              <div className="mobile-navigation-group">
                <button
                  ref={mobileMoreButtonRef}
                  type="button"
                  className={`mobile-more-toggle${
                    moreActive ? ' active' : ''
                  }`}
                  aria-expanded={mobileMoreOpen}
                  aria-controls="mobile-more-navigation"
                  onClick={() =>
                    setMobileMoreOpen((current) => !current)
                  }
                >
                  More
                  <span aria-hidden="true">
                    {mobileMoreOpen ? '▴' : '▾'}
                  </span>
                </button>

                <div
                  id="mobile-more-navigation"
                  className={`mobile-more-menu${
                    mobileMoreOpen ? ' is-open' : ''
                  }`}
                  aria-hidden={!mobileMoreOpen}
                  inert={!mobileMoreOpen}
                >
                  {moreLinks.map((link) => (
                    <NavLink
                      key={link.to}
                      to={link.to}
                      onClick={() => closeMenu()}
                    >
                      {link.label}
                    </NavLink>
                  ))}
                </div>
              </div>

              <div className="mobile-navigation-actions">
                <Link
                  to="/login"
                  className="mobile-login-link"
                  onClick={() => closeMenu()}
                >
                  Login
                </Link>

                <Link
                  to="/apply"
                  className="apply-button"
                  onClick={() => closeMenu()}
                >
                  Join Us
                </Link>
              </div>
            </nav>
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1}>
        <Outlet />
      </main>

      <footer className="site-footer">
        <div className="footer-main">
          <div className="container footer-grid">
            {/* Association identity */}
            <div className="footer-brand">
              <Link
                to="/"
                className="footer-logo-link"
                aria-label="JKUAT-SSSSA home"
              >
                <img
                  src="/images/jkuat-ssssa_logo.jpg"
                  alt="JKUAT-SSSSA"
                  className="footer-logo"
                />
              </Link>

              <h2>
                JKUAT South Sudanese and Sudanese Students Association
              </h2>

              <p>
                Bringing students together through culture, leadership,
                academic development and a shared sense of community.
              </p>

              <span className="footer-tagline">
                United in diversity. Stronger together.
              </span>

              <div className="footer-social">
              <h3>Follow Our Community</h3>

              <div className="footer-social-links">
                <a href="#" aria-label="Facebook" title="Facebook">
                  <i className="fa-brands fa-facebook-f" aria-hidden="true" />
                </a>

                <a href="#" aria-label="LinkedIn" title="LinkedIn">
                  <i className="fa-brands fa-linkedin-in" aria-hidden="true" />
                </a>

                <a href="#" aria-label="Instagram" title="Instagram">
                  <i className="fa-brands fa-instagram" aria-hidden="true" />
                </a>

                <a href="#" aria-label="X (Twitter)" title="X (Twitter)">
                  <i className="fa-brands fa-x-twitter" aria-hidden="true" />
                </a>
              </div>
            </div>
            </div>

            {/* Explore */}
            <div className="footer-column">
              <h3>Explore</h3>
              <ul>
                <li><Link to="/">Home</Link></li>
                <li><Link to="/about">About Us</Link></li>
                <li><Link to="/events">Events</Link></li>
                <li><Link to="/news">News</Link></li>
                <li><Link to="/gallery">Gallery</Link></li>
              </ul>
            </div>

            {/* Community */}
            <div className="footer-column">
              <h3>Our Community</h3>
              <ul>
                <li><Link to="/membership">Membership</Link></li>
                <li><Link to="/leadership">Leadership</Link></li>
                <li><Link to="/opportunities">Opportunities</Link></li>
                <li><Link to="/contact">Contact Us</Link></li>
              </ul>
            </div>

            {/* Call to action */}
            <div className="footer-cta">
              <span className="footer-eyebrow">BE PART OF SOMETHING</span>
              <h3>Find your community. Make your impact.</h3>
              <p>
                Connect, participate and grow with the South Sudanese and
                Sudanese student community at JKUAT and PAUSTI.
              </p>

              <Link to="/apply" className="footer-join-button">
                Join Our Community
                <span aria-hidden="true">→</span>
              </Link>
            </div>
          </div>
        </div>

        {/* Footer bottom bar */}
        <div className="footer-bottom">
          <div className="container footer-bottom-content">
            <p>
              © {new Date().getFullYear()} JKUAT-SSSSA.
              All rights reserved.
            </p>

            <p className="footer-bottom-motto">
              Technology with purpose. Solutions with impact.
            </p>
          </div>
        </div>
      </footer>
    </div>
  )
}

export default PublicLayout
