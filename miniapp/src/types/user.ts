export interface User {
  id: string
  nickname: string
  avatar_url: string | null
  gender: 'female' | 'male' | null
  created_at: string
  updated_at: string
}

export interface AuthResponse {
  access_token: string
  token_type: 'bearer'
  user: User
  auth_mode?: 'development' | 'wechat'
}
