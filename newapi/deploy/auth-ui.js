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


  /* 仪表盘：隐藏“剩余额度”标签与其数值（内部不限额，显示出来只是噪音）
   * 只作用于 /dashboard*，避免影响管理员编辑用户/令牌表单里的额度字段。 */
  var quotaLabel = /^(剩余额度|Credit remaining|Remaining Quota)(\s*[(（].*)?$/;

  function hideRemainingQuota() {
    if (path.indexOf('/dashboard') !== 0) return;
    document.querySelectorAll('span').forEach(function (s) {
      if (!quotaLabel.test((s.textContent || '').trim())) return;
      var row = s.closest('div');
      if (row) row.style.display = 'none';
      var next = row && row.nextElementSibling;
      if (next && String(next.className || '').indexOf('font-mono') !== -1) {
        next.style.display = 'none';
      }
    });
  }


  /* 令牌创建：内部不限额，隐藏用户看不懂也用不上的选项
   * 额度（默认无限）、有效期（默认不过期）、高级设置（模型限制/IP/分组，默认跟随用户分组）
   * 只作用于 /keys 页面的创建/编辑抽屉，表单默认值本身就是正确值。 */

  /* 编辑已存在的令牌时开放全部选项（模型限制/有效期/额度等）；
   * 创建时仍保持精简，用户只填名称即可。编辑/创建靠抽屉标题区分。 */
  function isTokenEditMode() {
    var text = document.body ? (document.body.textContent || '') : '';
    return /更新\s*API\s*密钥|Update\s+API\s+Key/i.test(text);
  }

  function hideTokenExtras() {
    if (path.indexOf('/keys') !== 0) return;
    var form = document.getElementById('api-key-form');
    if (!form) return;
    if (isTokenEditMode()) return;
    form.querySelectorAll('section').forEach(function (sec) {
      var h = sec.querySelector('h3');
      var title = h ? (h.textContent || '').trim() : '';
      if (/^(额度设置|Quota Settings|高级设置|Advanced Settings)$/.test(title)) {
        sec.style.display = 'none';
      }
    });
    form.querySelectorAll('[data-slot="form-item"]').forEach(function (item) {
      var label = item.querySelector('[data-slot="form-label"]') || item.querySelector('label');
      var text = label ? (label.textContent || '').trim() : '';
      if (/^(有效期|过期时间|Expiration Time)/.test(text)) item.style.display = 'none';
    });
  }

  function run() {
    hideSignup();
    hidePasswordForm();
    hideRemainingQuota();
    hideTokenExtras();
  }

  new MutationObserver(run).observe(document.documentElement, { childList: true, subtree: true });
  run();
})();
