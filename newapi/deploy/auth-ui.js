/* 登录页定制（由 nginx 注入）：
 * - 隐藏“没有账号？注册”入口与所有 /sign-up 链接
 * - 默认隐藏账号/密码表单，仅保留统一身份（tri.local）登录
 * - 管理员访问 /sign-in?admin=1 时显示密码表单
 */
(function () {
  var path = location.pathname;
  var admin = /(?:^|[?&])admin=1(?:$|&)/.test(location.search);

  function hideSignup() {
    document.querySelectorAll('a[href="/sign-up"]').forEach(function (a) {
      var p = a.closest('p');
      (p || a).style.display = 'none';
    });
  }

  function hidePasswordForm() {
    if (admin) return;
    if (path !== '/sign-in' && path !== '/') return;
    var form = document.querySelector('form');
    if (!form) return;
    form.querySelectorAll('[data-slot="form-item"]').forEach(function (el) {
      el.style.display = 'none';
    });
    var btn = form.querySelector('button[type="submit"]');
    if (btn) btn.style.display = 'none';
  }

  function run() {
    hideSignup();
    hidePasswordForm();
  }

  new MutationObserver(run).observe(document.documentElement, { childList: true, subtree: true });
  run();
})();
