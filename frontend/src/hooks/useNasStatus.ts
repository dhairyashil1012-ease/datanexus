import { useQuery } from '@tanstack/react-query'

import { getNasStatus } from '@/api/nas'
import { nasKeys } from '@/hooks/queryKeys'

export function useNasStatus() {
  return useQuery({
    queryKey: nasKeys.status(),
    queryFn: getNasStatus,
    refetchInterval: 600_000,
    staleTime: 540_000,
    refetchOnWindowFocus: false,
    refetchIntervalInBackground: false,
  })
}
