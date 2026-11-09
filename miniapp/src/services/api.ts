import type { PlanListResponse, Trip } from '../types/contracts'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE'
  data?: any
}

function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return new Promise((resolve, reject) => {
    uni.request({
      url: `${API_BASE_URL}${path}`,
      method: options.method || 'GET',
      data: options.data,
      timeout: 15000,
      success: (response) => {
        if (response.statusCode >= 200 && response.statusCode < 300) {
          resolve(response.data as T)
          return
        }
        reject(new Error(`请求失败：${response.statusCode}`))
      },
      fail: (error) => reject(new Error(error.errMsg || '无法连接后端')),
    })
  })
}

export const api = {
  getTrip: (tripId: string) => request<Trip>(`/api/trips/${tripId}`),
  generatePlans: (tripId: string) => request<PlanListResponse>(`/api/trips/${tripId}/generate`, { method: 'POST' }),
  getPlans: (tripId: string) => request<PlanListResponse>(`/api/trips/${tripId}/plans`),
}

