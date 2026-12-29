
import { Link } from 'react-router'
import UpcomingEventsSection from '../components/UpcomingEventsSection'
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
              A vibrant community of South Sudanese and Sudanese students
              at JKUAT and PAUSTI, united by academic excellence, cultural
              identity, leadership and a shared commitment to making an impact.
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

          <div className="hero-visual">
            <img 
              src="/images/hero-section-photo.jpeg"
              alt = "Members of the JKUAT South Sudanese and Sudanese Students Association at JKUAT and PAUSTI gathered together."
              className="hero-image"
            />
          </div>
        </div>
      </section>

      <section className="welcome-section">
        <div className="container">
          <span className="section-label">WHO WE ARE</span>
          <h2>A home for unity, identity and shared ambition.</h2>

          <p>
            JKUAT South Sudanese and Sudanese Students Association
            (JKUAT-SSSSA) is a student-led community bringing together
            South Sudanese and Sudanese students at Jomo Kenyatta
            University of Agriculture and Technology (JKUAT) and Pan
            African University Institute for Basic Sciences, Technology
            and Innovation (PAUSTI).
          </p>
          <p>
            We provide a platform for cultural connection, academic
            growth, leadership, student representation and mutual
            support. United by our shared identity and aspirations,
            we work to create a welcoming community where every member
            can belong, contribute and thrive.
          </p>

          <Link to="/about" className="text-link">
            Learn more about us →
          </Link>
        </div>
      </section>

      <section className="what-we-do-section">
        <div className="container">
          <div className="what-we-do-heading">
            <span className="section-label">WHAT WE DO</span>
            <h2>Creating opportunities. Building community.</h2>
            <p>
              We bring students together through initiatives that promote
              academic excellence, cultural connection, student welfare and
              meaningful participation in university life.          
            </p>
            </div>

            <div className ="what-we-do-grid">
              <article className="what-we-do-card">
                <span className="what-we-do-number">01</span>
                <h3>Academic and Professional Development</h3>
                <p>
                  Encouraging academic excellence, knowledge sharing,
                  mentorship and opportunities for professional growth through workshops,
                  seminars and collaborative learning.
                </p>
              </article>

              <article className="what-we-do-card">
                <span className="what-we-do-number">02</span>
                <h3>Cultural and Identity</h3>
                <p>
                  Celebrating our heritage, preserving cultural identity
                  and promoting understanding through cultural exchanges.
                </p>
              </article>
              <article className="what-we-do-card">
                <span className="what-we-do-number">03</span>
                <h3>Student Welfare and Representation</h3>
                <p>
                  Promoting members' interests, supporting student welfare
                  and providing a collective voice within the university community 
                  through advocacy and representation.
                </p>
              </article>
              <article className="what-we-do-card">
                <span className="what-we-do-number">04</span>
                <h3>Leadership and Community Engagement</h3>
                <p>
                  Creating opportunities for leadership, collaboration, service
                  and meaningful community participation through student-led initiatives and projects.
                </p>
              </article>
            </div>
        </div>
      </section>

      <section className="highlights-section">
        <div className="container">
          <div className="highlights-heading">
            <span className="section-label">OUR COMMUNITY</span>
            <h2>More than an association. A community.</h2>
            <p>
              From JKUAT to PAUSTI, we bring together students from
              diverse backgrounds, united by shared identity, friendship
              and ambition. Our community provides a place to belong,
              grow, support one another and create lasting connections.
            </p>
          </div>

          <div className="highlights-grid">
            <article className="highlight-card">
              <span className="highlight-number">01</span>
              <h3>A shared Identity</h3>
              <p>
                Bringing South Sudanese and Sudanese students together
                while celebrating our diverse backgrounds and heritage.
              </p>
            </article>

            <article className="highlight-card">
              <span className="highlight-number">02</span>
              <h3>A sense of Belonging</h3>
              <p>
                Building a welcoming environment where members connect,
                support one another and feel part of a community.
              </p>
            </article>

            <article className="highlight-card">
              <span className="highlight-number">03</span>
              <h3>Growing Together</h3>
              <p>
                Creating lasting friendships, sharing experiences and 
                supporting each other through the journey of student life.
              </p>
            </article>
          </div>
        </div>
      </section>
      
      <UpcomingEventsSection />

      <section className="home-membership-section">
        <div className="container">
          <div>
            <span className="section-label">BE PART OF OUR COMMUNITY</span>
            <h2>Find your community. Make your impact.</h2>
            <p>
              Join a community of South Sudanese and Sudanese students
              at JKUAT and PAUSTI. Connect with fellow students,
              participate in meaningful activities and contribute to
              a stronger, more connected community.
            </p>
            <Link to="/apply" className="primary-button">
              Apply for Membership
            </Link>
          </div>
        </div>
      </section>
    </div>
  )
}

export default HomePage
