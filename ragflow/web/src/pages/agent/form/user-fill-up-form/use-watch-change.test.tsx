import { act, renderHook, waitFor } from '@testing-library/react';
import type { BaseNode } from '@/interfaces/database/agent';
import { useForm } from 'react-hook-form';
import { Operator } from '../../constant';
import useGraphStore from '../../store';
import { useWatchFormChange } from './use-watch-change';

describe('WaitingDialogue form persistence', () => {
  beforeEach(() => {
    useGraphStore.setState({
      nodes: [
        {
          id: 'waiting:1',
          type: 'ragNode',
          position: { x: 0, y: 0 },
          data: {
            label: Operator.WaitingDialogue,
            name: 'Await Response',
            form: {},
          },
        } satisfies BaseNode,
      ],
    });
  });

  it('stores declared input fields and outputs in the Canvas object schema', async () => {
    const { result } = renderHook(() => {
      const form = useForm<Record<string, any>>({
        defaultValues: {
          enable_tips: true,
          tips: 'Please approve this change.',
          inputs: [
            {
              key: 'answer',
              type: 'line',
              value: '',
              optional: false,
              name: 'Answer',
              options: [],
            },
          ],
        },
      });
      useWatchFormChange('waiting:1', form);
      return form;
    });

    await waitFor(() => {
      const saved = useGraphStore.getState().nodes[0].data.form;
      expect(saved?.inputs).toEqual({
        answer: {
          type: 'line',
          value: '',
          optional: false,
          name: 'Answer',
          options: [],
        },
      });
      expect(saved?.outputs).toEqual(saved?.inputs);
    });

    act(() => {
      result.current.setValue('tips', 'Please confirm deployment.', {
        shouldDirty: true,
      });
    });

    await waitFor(() => {
      const saved = useGraphStore.getState().nodes[0].data.form;
      expect(saved?.tips).toBe('Please confirm deployment.');
      expect(saved?.inputs).toHaveProperty('answer');
      expect(saved?.outputs).toEqual(saved?.inputs);
    });
  });
});
