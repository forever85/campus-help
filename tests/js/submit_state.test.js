/* 前端脚本行为测试：AJAX 提交失败后，提交按钮必须能恢复。
 *
 * 覆盖 app/static/js/app.js 里的两件事：
 *   1. 防重复提交：提交后按钮禁用、显示加载文案；
 *   2. resetSubmitState()：请求失败后把按钮和 submitting 标记放回去。
 *
 * 跑法：node tests/js/submit_state.test.js
 * （pytest 里由 tests/test_batch1_fixes.py 调用；没有 node 时那条用例会跳过）
 */

'use strict';

const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const APP_JS =
  process.env.APP_JS || path.join(__dirname, '..', '..', 'app', 'static', 'js', 'app.js');

// ---- 最小 DOM 桩 ----
// 只实现 app.js 用到的那几个接口：事件监听、事件冒泡、querySelector。
function makeTarget() {
  return {
    _listeners: {},
    parent: null,
    addEventListener(type, fn) {
      (this._listeners[type] = this._listeners[type] || []).push(fn);
    },
    // 真实 DOM 里是「目标先触发，再冒泡到 document」，这里保持同样的顺序
    dispatch(event) {
      // target 只在最初那次赋值，冒泡时保持不变（真实 DOM 也是这样）
      if (!event.target) event.target = this;
      (this._listeners[event.type] || []).forEach((fn) => fn(event));
      if (this.parent) this.parent.dispatch(event);
    }
  };
}

const documentStub = makeTarget();
documentStub.querySelector = function () { return null; };
documentStub.getElementById = function () { return null; };

globalThis.window = globalThis;
globalThis.document = documentStub;

// fetch 打桩：模拟后端返回业务错误（预约时间不合法）
globalThis.fetch = async function () {
  return {
    json: async function () {
      return { code: 40001, message: '期望时间必须晚于当前时间' };
    }
  };
};

vm.runInThisContext(fs.readFileSync(APP_JS, 'utf8'), { filename: APP_JS });

assert.strictEqual(
  typeof globalThis.resetSubmitState,
  'function',
  'app.js 必须暴露 resetSubmitState()'
);

// ---- 造一个下单表单（与 content/detail.html 里的写法一致）----
const button = {
  type: 'submit',
  disabled: false,
  innerHTML: '提交预约',
  dataset: {}
};

const form = makeTarget();
form.parent = documentStub;
form.dataset = {};
form.querySelector = function (selector) {
  return selector.indexOf('submit') !== -1 ? button : null;
};

const errorBox = { textContent: '', shown: false };

form.addEventListener('submit', function (event) {
  event.preventDefault();
  errorBox.shown = true;
  globalThis
    .apiRequest('/api/orders', { method: 'POST', body: {} })
    .then(function () {
      /* 成功会跳转页面，这里用不到 */
    })
    .catch(function (err) {
      globalThis.resetSubmitState(form);
      errorBox.textContent = err.message;
    });
});

function submitEvent() {
  return {
    type: 'submit',
    defaultPrevented: false,
    preventDefault() {
      this.defaultPrevented = true;
    }
  };
}

const docSubmit = documentStub._listeners.submit[0];

async function main() {
  // 1. 提交后按钮应禁用并显示加载文案（防重复提交）
  form.dispatch(submitEvent());
  assert.strictEqual(button.disabled, true, '提交中按钮应禁用');
  assert.ok(
    button.innerHTML.indexOf('处理中') !== -1,
    '提交中按钮应显示加载文案，实际：' + button.innerHTML
  );

  // 2. 提交中再提交一次要被拦掉
  let prevented = false;
  docSubmit({
    target: form,
    preventDefault() {
      prevented = true;
    }
  });
  assert.strictEqual(prevented, true, '提交中重复提交应被拦掉');

  // 3. 请求失败 → catch 里调 resetSubmitState → 按钮恢复
  await new Promise((resolve) => setTimeout(resolve, 20));

  assert.strictEqual(button.disabled, false, '失败后按钮应恢复可用');
  assert.strictEqual(button.innerHTML, '提交预约', '失败后按钮文案应恢复原样');
  assert.strictEqual(
    form.dataset.submitting,
    undefined,
    '失败后 form.dataset.submitting 应被清掉'
  );
  assert.strictEqual(
    errorBox.textContent,
    '期望时间必须晚于当前时间',
    '失败原因要显示给用户'
  );

  // 4. 恢复之后还能再提交（不会被 submitting 标记挡住）
  let preventedAfterReset = false;
  docSubmit({
    target: form,
    preventDefault() {
      preventedAfterReset = true;
    }
  });
  assert.strictEqual(preventedAfterReset, false, '恢复后不应再拦提交');
  assert.strictEqual(button.disabled, true, '恢复后再次提交应重新禁用按钮');

  console.log('ok - 提交按钮在请求失败后能恢复');
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
