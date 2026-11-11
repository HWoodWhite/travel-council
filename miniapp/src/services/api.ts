import { planApi } from './modules/plans'
import { tripApi } from './modules/trips'

// 兼容现有页面。新页面应按模块导入 tripApi、planApi 等，减少多人修改同一文件。
export const api = {
  getTrip: tripApi.get,
  createTrip: tripApi.create,
  generatePlans: planApi.generate,
  getPlans: planApi.getCurrent,
}

