import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { api } from './api'

export function useProjectId(): number {
  const { pid } = useParams()
  return Number(pid)
}

export function useSystem() {
  return useQuery({ queryKey: ['system'], queryFn: api.system, staleTime: 60_000 })
}
