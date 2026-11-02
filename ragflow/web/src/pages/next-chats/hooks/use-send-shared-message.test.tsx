import { renderHook } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { useGetSharedChatSearchParams } from './use-send-shared-message';

describe('useGetSharedChatSearchParams', () => {
  it('keeps extracted data stable until search parameters change', () => {
    const wrapper = ({ children }: React.PropsWithChildren) => (
      <MemoryRouter initialEntries={['/share?data_tenant=acme&from=chat']}>
        {children}
      </MemoryRouter>
    );
    const { result, rerender } = renderHook(
      () => useGetSharedChatSearchParams(),
      { wrapper },
    );
    const firstData = result.current.data;

    rerender();

    expect(result.current.data).toBe(firstData);
    expect(result.current.data).toEqual({ tenant: 'acme' });
  });
});
