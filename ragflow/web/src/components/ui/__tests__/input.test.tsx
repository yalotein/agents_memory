import { fireEvent, render, screen } from '@testing-library/react';
import { Input } from '../input';

describe('Input', () => {
  it('uses updated controlled values and handlers and toggles password visibility', () => {
    const previousHandler = jest.fn();
    const currentHandler = jest.fn();
    const { rerender } = render(
      <Input
        aria-label="Password"
        type="password"
        value="old"
        onChange={previousHandler}
      />,
    );

    let input = screen.getByLabelText('Password') as HTMLInputElement;
    expect(input).toHaveValue('old');
    expect(input.type).toBe('password');

    rerender(
      <Input
        aria-label="Password"
        type="password"
        value="new"
        onChange={currentHandler}
      />,
    );
    input = screen.getByLabelText('Password') as HTMLInputElement;
    expect(input).toHaveValue('new');
    fireEvent.change(input, { target: { value: 'latest' } });
    expect(currentHandler).toHaveBeenCalledTimes(1);
    expect(previousHandler).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'text');
  });
});
