import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { SavingButton } from './saving-button';

const onSubmit = jest.fn();

function Harness() {
  const form = useForm({ defaultValues: { name: 'QA dataset' } });

  return (
    <FormProvider {...form}>
      <form onSubmit={form.handleSubmit(onSubmit)}>
        <SavingButton />
      </form>
    </FormProvider>
  );
}

describe('Dataset settings save button', () => {
  beforeEach(() => onSubmit.mockClear());

  it('submits the parent form so button and Enter use the same save handler', async () => {
    render(<Harness />);

    expect(screen.getByTestId('ds-settings-page-save-btn')).toHaveAttribute(
      'type',
      'submit',
    );
    fireEvent.click(screen.getByTestId('ds-settings-page-save-btn'));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith(
        { name: 'QA dataset' },
        expect.anything(),
      );
    });
  });
});
