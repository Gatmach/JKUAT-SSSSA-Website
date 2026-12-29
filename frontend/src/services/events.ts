import { apiRequest } from '../api/client'
import type { Event } from '../types/event'

export function getEvents(signal?: AbortSignal): Promise<Event[]> {
  return apiRequest<Event[]>('/events/', {
    method: 'GET',
    signal,
  })
}
