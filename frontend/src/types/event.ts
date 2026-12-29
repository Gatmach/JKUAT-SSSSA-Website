export type EventStatus =
  | 'DRAFT'
  | 'PENDING_APPROVAL'
  | 'PUBLISHED'
  | 'POSTPONED'
  | 'CANCELLED'
  | 'COMPLETED'

export type EventFormat = 'PHYSICAL' | 'ONLINE' | 'HYBRID'

export type EventVisibility =
  | 'PUBLIC'
  | 'MEMBERS_ONLY'
  | 'RESTRICTED'

export type EventEligibility =
  | 'ALL_ACTIVE_MEMBERS'
  | 'RESTRICTED'

export interface EventCategory {
  id: number
  name: string
  slug: string
  description: string
  is_active: boolean
  sort_order: number
}

export interface Event {
  id: number
  title: string
  description: string
  category: EventCategory
  event_format: EventFormat
  visibility: EventVisibility
  eligibility: EventEligibility
  start_at: string
  end_at: string
  event_timezone: string
  venue: string
  online_meeting_url: string
  registration_opens_at: string | null
  registration_closes_at: string | null
  capacity: number | null
  contact_email: string
  contact_phone: string
  status: EventStatus
  primary_coordinator: number
  primary_coordinator_email: string
  is_featured: boolean
  postponement_reason: string
  cancelled_at: string | null
  cancellation_reason: string
  completed_at: string | null
  created_at: string
  updated_at: string
}
