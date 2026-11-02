import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import kbService from '@/services/knowledge-service';
import { useFetchKnowledgeMetadataKeys } from '../use-dataset-metadata-fields';

jest.mock('@/services/knowledge-service', () => ({
  __esModule: true,
  default: { getMeta: jest.fn() },
}));

function wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => jest.clearAllMocks());

it('requests documented dataset_ids and derives fields from flattened metadata', async () => {
  jest.mocked(kbService.getMeta).mockImplementation(async () => ({
    data: {
      data: { tags: { blue: ['doc-1'] }, author: { analyst: ['doc-1'] } },
    },
  }));
  const { result } = renderHook(
    () => useFetchKnowledgeMetadataKeys(['b', 'a']),
    { wrapper },
  );
  await waitFor(() => expect(result.current.data).toEqual(['author', 'tags']));
  expect(kbService.getMeta).toHaveBeenCalledWith({ dataset_ids: 'a,b' });
});

it('does not send an invalid request when no dataset is selected', () => {
  const { result } = renderHook(() => useFetchKnowledgeMetadataKeys([]), {
    wrapper,
  });
  expect(result.current.data).toEqual([]);
  expect(kbService.getMeta).not.toHaveBeenCalled();
});
