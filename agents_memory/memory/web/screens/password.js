// #/password?token=: set the password from a one-time link, then sign in.
import { api } from '../api.js';
import { navigate } from '../app.js';
import { t } from '../i18n.js';
import { el, field, formCard, localError, setTitle, submitButton, toast } from '../ui.js';
import { PASSWORD } from './signin.js';

export async function render(main) {
  setTitle('password.title');
  // Read at submit time from the hash; never kept anywhere else.
  const token = () => new URLSearchParams(location.hash.split('?')[1] || '').get('token') || '';
  main.append(el('h1', { text: t('password.title'), attrs: { tabindex: -1 } }), formCard([
    field(t('password.new'), { name: 'password', ...PASSWORD }),
    field(t('password.confirm'), { name: 'confirm', ...PASSWORD }),
    el('div', { className: 'actions' }, [submitButton(t('password.submit'))]),
  ], async ({ password, confirm }, node) => {
    if (password !== confirm) throw localError('password.mismatch');
    try {
      await api('/am/v1/auth/password', { method: 'POST', body: { token: token(), password } });
    } catch (error) {
      if (error.code === 'TOKEN_INVALID' && !node.nextElementSibling) {
        node.after(el('p', {}, [el('a', { text: t('signin.back'), attrs: { href: '#/signin' } })]));
      }
      throw error;
    }
    navigate('#/signin');
    toast(t('password.done'));
  }));
}
