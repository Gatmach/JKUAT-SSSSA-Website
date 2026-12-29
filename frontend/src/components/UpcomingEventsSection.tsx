import { useEffect, useState } from 'react'
import { ApiError } from '../api/client'
import { getEvents } from '../services/events'
import type { Event } from '../types/event'
import './UpcomingEventsSection.css'

function formatEventDate(date: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-KE', {
    weekday: 'short',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    timeZone,
  }).format(new Date(date))
}

function formatEventTime(date: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-KE', {
    hour: 'numeric',
    minute: '2-digit',
    timeZone,
  }).format(new Date(date))
}

function getEventLocation(event: Event): string {
  if (event.event_format === 'ONLINE') {
    return 'Online event'
  }

  if (event.event_format === 'HYBRID') {
    return event.venue ? `${event.venue} · Hybrid` : 'Hybrid event'
  }

  return event.venue || 'Venue to be announced'
}

function UpcomingEventsSection() {
  const [events, setEvents] = useState<Event[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [retryCount, setRetryCount] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadEvents() {
      setLoading(true)
      setError('')

      try {
        const data = await getEvents(controller.signal)
        setEvents(data)
      } catch (err) {
        if (controller.signal.aborted) return

        if (err instanceof ApiError) {
          setError(err.message)
        } else {
          setError(
            'We could not load upcoming events. Please try again.',
          )
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }

    void loadEvents()

    return () => controller.abort()
  }, [retryCount])

  const now = Date.now()

  const upcomingEvents = events
    .filter((event) => {
      const endTime = new Date(event.end_at).getTime()
      return Number.isFinite(endTime) && endTime >= now
    })
    .sort(
      (a, b) =>
        new Date(a.start_at).getTime() -
        new Date(b.start_at).getTime(),
    )
    .slice(0, 3)

  return (
    <section className="upcoming-events-section">
      <div className="container">
        <div className="upcoming-events-heading">
          <span className="section-label">WHAT'S HAPPENING</span>
          <h2>Upcoming Events</h2>
          <p>
            Stay connected with our community through events,
            activities and opportunities to learn, connect and grow.
          </p>
        </div>

        {loading && (
          <div className="events-message" role="status">
            Loading upcoming events...
          </div>
        )}

        {!loading && error && (
          <div className="events-message events-error" role="alert">
            <p>{error}</p>
            <button
              type="button"
              className="events-retry-button"
              onClick={() => setRetryCount((count) => count + 1)}
            >
              Try again
            </button>
          </div>
        )}

        {!loading && !error && upcomingEvents.length === 0 && (
          <div className="events-message">
            <h3>No upcoming events at the moment.</h3>
            <p>
              Check back soon for announcements and upcoming
              activities from our community.
            </p>
          </div>
        )}

        {!loading && !error && upcomingEvents.length > 0 && (
          <div className="upcoming-events-grid">
            {upcomingEvents.map((event) => (
              <article className="upcoming-event-card" key={event.id}>
                <div className="upcoming-event-card-top">
                  <span className="upcoming-event-category">
                    {event.category.name}
                  </span>

                  {event.is_featured && (
                    <span className="upcoming-event-featured">
                      Featured
                    </span>
                  )}
                </div>

                <h3>{event.title}</h3>

                <p className="upcoming-event-description">
                  {event.description}
                </p>

                <div className="upcoming-event-details">
                  <p>
                    <span>Date</span>
                    {formatEventDate(
                      event.start_at,
                      event.event_timezone,
                    )}
                  </p>

                  <p>
                    <span>Time</span>
                    {formatEventTime(
                      event.start_at,
                      event.event_timezone,
                    )}
                    {' – '}
                    {formatEventTime(
                      event.end_at,
                      event.event_timezone,
                    )}
                  </p>

                  <p>
                    <span>Location</span>
                    {getEventLocation(event)}
                  </p>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    </section>
  )
}

export default UpcomingEventsSection
