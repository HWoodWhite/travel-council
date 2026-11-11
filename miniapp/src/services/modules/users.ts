import type { User } from '../../types/user'
import { cacheCurrentUser } from './auth'
import { request } from '../request'

function remember(promise: Promise<User>) {
  return promise.then((user) => {
    cacheCurrentUser(user)
    return user
  })
}

export const userApi = {
  me: () => remember(request<User>('/api/users/me')),
  update: (nickname: string, gender?: User['gender']) => remember(request<User>('/api/users/me', {
    method: 'PUT',
    data: { nickname, ...(gender ? { gender } : {}) },
  })),
  uploadAvatar: (dataUrl: string) => remember(request<User>('/api/users/me/avatar', {
    method: 'POST',
    data: { data_url: dataUrl },
  })),
}
