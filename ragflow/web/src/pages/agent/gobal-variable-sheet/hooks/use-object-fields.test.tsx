import { renderHook } from '@testing-library/react';
import { useObjectFields } from './use-object-fields';

describe('useObjectFields object validation', () => {
  it('accepts valid nested keys and rejects invalid keys in arrays', () => {
    const { result } = renderHook(() => useObjectFields());

    expect(
      result.current.objectValidate({ valid_key: [{ nested2: 'value' }] }),
    ).toBe(true);
    expect(() =>
      result.current.objectValidate({ items: [{ 'invalid key': 'value' }] }),
    ).toThrow();
  });
});
