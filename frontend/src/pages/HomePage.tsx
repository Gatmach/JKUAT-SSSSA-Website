
import { Link } from 'react-router'
import './HomePage.css'

function HomePage() {
  return (
    <div className="home-page">
      <section className="hero-section">
        <div className="container hero-content">
          <div className="hero-copy">
            <span className="hero-label">
              JKUAT & PAUSTI
            </span>

            <h1>
              United in diversity.
              <br />
              <span>Stronger together.</span>
            </h1>

            <p className="hero-description">
              A community of South Sudanese and Sudanese students and scholars
              at JKUAT and PAUSTI, committed to academic excellence, cultural
              identity, leadership and meaningful impact.
            </p>

            <div className="hero-actions">
              <Link to="/apply" className="primary-button">
                Become a Member
              </Link>

              <Link to="/about" className="secondary-button">
                Discover Our Association
              </Link>
            </div>
          </div>
        </div>
      </section>

      <section className="welcome-section">
        <div className="container">
          <span className="section-label">WHO WE ARE</span>
          <h2>A community built on unity and purpose.</h2>

          <p>
            We bring together students and scholars to create opportunities
            for connection, academic growth, cultural exchange and collective
            development. Through collaboration and service, we aim to make
            university life more meaningful for our members.
          </p>

          <Link to="/about" className="text-link">
            Learn more about us →
          </Link>
        </div>
      </section>

      <section className="highlights-section">
        <div className="container">
          <div className="highlights-heading">
            <span className="section-label">OUR COMMUNITY</span>
            <h2>What brings us together.</h2>
            <p>
              We create opportunities for students and scholars to learn,
              connect and contribute through shared experiences and purpose.
            </p>
          </div>

          <div className="highlights-grid">
            <article className="highlight-card">
              <span className="highlight-number">01</span>
              <h3>Academic Excellence</h3>
              <p>
                Encouraging learning, knowledge sharing and academic growth
                through collaboration and mutual support.
              </p>
            </article>

            <article className="highlight-card">
              <span className="highlight-number">02</span>
              <h3>Cultural Identity and Unity</h3>
              <p>
                Celebrating our cultures, preserving our identity and
                strengthening bonds across our diverse community.
              </p>
            </article>

            <article className="highlight-card">
              <span className="highlight-number">03</span>
              <h3>Leadership and Service</h3>
              <p>
                Developing responsible leaders and creating opportunities
                to serve our members and wider community.
              </p>
            </article>
          </div>
        </div>
      </section>

      <section className="home-membership-section">
        <div className="container">
          <div>
            <span className="section-label">BE PART OF OUR COMMUNITY</span>
            <h2>Your journey is better together.</h2>
            <p>
              Connect with fellow students, participate in association
              activities and contribute to a stronger student community.
            </p>
          </div>

          <Link to="/apply" className="primary-button">
            Apply for Membership
          </Link>
        </div>
      </section>
    </div>
  )
}

export default HomePage
