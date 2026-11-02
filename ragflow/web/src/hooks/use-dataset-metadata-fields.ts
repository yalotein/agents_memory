import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import kbService from '@/services/knowledge-service';

export const MetadataFieldKeys = {
  list: (datasetIds: string[]) => ['fetchMetadataKeys', datasetIds] as const,
};

export function useFetchKnowledgeMetadataKeys(kbIds: string[] = []) {
  const sortedKbIds = useMemo(() => [...kbIds].sort(), [kbIds]);
  const { data, isFetching: loading } = useQuery<string[]>({
    queryKey: MetadataFieldKeys.list(sortedKbIds),
    initialData: [],
    enabled: sortedKbIds.length > 0,
    gcTime: 0,
    queryFn: async () => {
      const { data } = await kbService.getMeta({
        dataset_ids: sortedKbIds.join(','),
      });
      const metadata = data?.data;
      return metadata &&
        typeof metadata === 'object' &&
        !Array.isArray(metadata)
        ? Object.keys(metadata).sort()
        : [];
    },
  });
  return { data, loading };
}
