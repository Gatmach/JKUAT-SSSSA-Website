
import { Link, Outlet } from 'react-router'
import './PublicLayout.css'


function PublicLayout() {
  return (
    <div className="public-layout">
      <header className="site-header">
        <div className="container">
          <Link to="/" className="site-brand">
            <span className="brand-name">JKUAT-SSSSA</span>
            <span className="brand-description">
              South Sudanese and Sudanese Students Association at JKUAT and PAUSTI
            </span>
          </Link>

          <nav className="main-navigation" aria-label="Main navigation">
            <Link to="/">Home</Link>
            <Link to="/about">About</Link>
            <Link to="/events">Events</Link>
            <Link to="/membership">Membership</Link>
          </nav>

          <div className="header-actions">
            <Link to="/login" className="login-link">
              Login
            </Link>
            <Link to="/apply" className="apply-button">
              Join Us
            </Link>
          </div>
        </div>
      </header>

      <main>
        <Outlet />
      </main>

      <footer className="site-footer">
        <div className="container">
          <p>
            © {new Date().getFullYear()} JKUAT South Sudanese and Sudanese
            Students Association at JKUAT and PAUSTI.
          </p>
          <p>Technology with purpose. Solutions with impact.</p>
        </div>
      </footer>
    </div>
  )
}

export default PublicLayout
