/* 校园帮 · 全站交互
   口径见 SRS 9.3：
     2. 提交按钮点击后立即禁用并显示加载状态，防止重复提交；
     3. 删除、下架、封禁、扣分等操作必须二次确认；
     5. 成功操作使用轻提示（Toast），失败使用明确原因。 */

(function () {
  'use strict';

  // ---- 二次确认 ----
  // 用法：<button data-confirm="确定下架这条内容吗？">
  document.addEventListener('click', function (event) {
    var trigger = event.target.closest('[data-confirm]');
    if (!trigger) return;
    if (!window.confirm(trigger.getAttribute('data-confirm'))) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  });

  // ---- 防止重复提交 ----
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (form.dataset.submitting === '1') {
      event.preventDefault();
      return;
    }
    var button = form.querySelector('button[type="submit"], input[type="submit"]');
    if (!button) return;
    markSubmitting(form, button);
  });

  // 标记为提交中：禁用按钮 + 换成加载文案。
  function markSubmitting(form, button) {
    form.dataset.submitting = '1';
    button.disabled = true;
    // 加加载文案；按钮禁用后文案仍可见
    var original = button.dataset.originalText || button.innerHTML;
    button.dataset.originalText = original;
    button.innerHTML = '<span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>处理中…';
  }

  // 恢复提交按钮。**AJAX 提交失败时必须调用**：
  // 上面的 submit 监听把按钮禁用、把 form.dataset.submitting 置成 '1'，
  // 只有这里能把它放回来。不调用的话按钮会一直卡在“处理中…”，
  // 而且 dataset.submitting 停在 '1'，之后连重新提交都会被拦掉。
  window.resetSubmitState = function (form) {
    if (!form) return;
    delete form.dataset.submitting;
    var button = form.querySelector('button[type="submit"], input[type="submit"]');
    if (!button) return;
    button.disabled = false;
    if (button.dataset.originalText) {
      button.innerHTML = button.dataset.originalText;
    }
  };

  // ---- 筛选条：下拉框一改就筛选 ----
  // 分类、校区、成色、排序这些是用鼠标选的，改完期望列表立刻跟着变，
  // 不用再去找「筛选」按钮（窄屏上那个按钮被挤到筛选条下面，最容易漏掉，
  // 用户会以为"点了没反应"）。
  // 价格上下限是手输的，所以只接管 select；输入框仍然靠「筛选」按钮提交。
  // 没有 JS 时表单照样能提交（按钮还在）。
  document.addEventListener('change', function (event) {
    var select = event.target;
    if (!select || select.tagName !== 'SELECT') return;
    if (typeof select.closest !== 'function') return;
    var form = select.closest('form[data-auto-submit]');
    if (!form) return;
    // requestSubmit() 会走 submit 事件，页面别处的防重复提交逻辑照样生效；
    // 老浏览器没有这个方法，退回 form.submit()。
    if (typeof form.requestSubmit === 'function') {
      form.requestSubmit();
    } else {
      form.submit();
    }
  });

  // ---- 轻提示（Toast） ----
  // 用法：showToast('已发布，等待审核', 'success')
  window.showToast = function (message, type) {
    var container = document.getElementById('toast-container');
    if (!container) {
      container = document.createElement('div');
      container.id = 'toast-container';
      container.className = 'toast-container position-fixed top-0 end-0 p-3';
      container.style.zIndex = '1080';
      document.body.appendChild(container);
    }
    var wrapper = document.createElement('div');
    wrapper.className = 'toast align-items-center border-0 text-bg-' + (type || 'success');
    wrapper.setAttribute('role', 'alert');
    wrapper.setAttribute('aria-live', 'assertive');
    wrapper.innerHTML =
      '<div class="d-flex"><div class="toast-body"></div>' +
      '<button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="关闭"></button></div>';
    wrapper.querySelector('.toast-body').textContent = message;
    container.appendChild(wrapper);
    var toast = new bootstrap.Toast(wrapper, { delay: 3000 });
    toast.show();
    wrapper.addEventListener('hidden.bs.toast', function () {
      wrapper.remove();
    });
  };

  // ---- fetch 统一错误处理 ----
  // 所有 /api/* 返回 {code, message, data}，非 0 业务码一律在这里转成提示。
  window.apiRequest = async function (url, options) {
    options = options || {};
    var config = Object.assign({ headers: {} }, options);
    config.headers = Object.assign(
      { 'Accept': 'application/json' },
      config.headers || {}
    );
    // /api/* 的写操作同样要过 CSRF（10.2），令牌来自 base.html 的 meta 标签
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content) {
      config.headers['X-CSRFToken'] = meta.content;
    }
    if (config.body && !(config.body instanceof FormData)) {
      config.headers['Content-Type'] = 'application/json';
      config.body = JSON.stringify(config.body);
    }
    var response = await fetch(url, config);
    var payload;
    try {
      payload = await response.json();
    } catch (err) {
      throw new Error('服务器返回了无法解析的内容');
    }
    if (payload.code !== 0) {
      throw new Error(payload.message || '操作失败');
    }
    return payload.data;
  };
})();
