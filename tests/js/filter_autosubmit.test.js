/* 前端脚本行为测试：筛选条里的下拉框一改就自动提交。
 *
 * 背景：二手集市/技能服务/悬赏任务三个列表页共用 content/list.html，
 * 分类、校区、成色、排序都是 <select>。改完选项必须再点一次「筛选」按钮
 * 列表才会变，窄屏上那个按钮还被挤到筛选条下面，用户会以为"点了没反应"。
 *
 * 覆盖 app/static/js/app.js 里的：
 *   1. 改动筛选条里的 select -> 自动提交表单；
 *   2. 改动普通表单里的 select（没有 data-auto-submit）-> 不自动提交；
 *   3. 输入框（价格上下限）不自动提交，靠「筛选」按钮。
 *
 * 跑法：node tests/js/filter_autosubmit.test.js
 * （pytest 里由 tests/test_filter_autosubmit.py 调用；没有 node 时那条用例会跳过）
 */

'use strict';

const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const APP_JS =
  process.env.APP_JS || path.join(__dirname, '..', '..', 'app', 'static', 'js', 'app.js');

// ---- 最小 DOM 桩 ----
function makeTarget() {
  return {
    _listeners: {},
    parent: null,
    tagName: 'DIV',
    addEventListener(type, fn) {
      (this._listeners[type] = this._listeners[type] || []).push(fn);
    },
    dispatch(event) {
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
globalThis.fetch = async function () {
  return { json: async function () { return { code: 0, message: 'ok', data: {} }; } };
};

vm.runInThisContext(fs.readFileSync(APP_JS, 'utf8'), { filename: APP_JS });

// ---- 造一个筛选表单（与 content/list.html 的写法一致）----
function makeFilterForm() {
  const form = makeTarget();
  form.parent = documentStub;
  form.dataset = {};
  form.submitted = 0;
  form.submit = function () {
    this.submitted += 1;
  };
  form.requestSubmit = function () {
    this.submitted += 1;
  };
  form.querySelector = function () { return null; };
  return form;
}

function makeSelect(form, tagName) {
  const select = makeTarget();
  select.parent = form;
  select.tagName = tagName || 'SELECT';
  select.closest = function (selector) {
    // 只认 form[data-auto-submit]
    if (selector === 'form[data-auto-submit]') {
      return form.hasAutoSubmit ? form : null;
    }
    return null;
  };
  return select;
}

function changeEvent(target) {
  return { type: 'change', target: target };
}

const docChange = documentStub._listeners.change[0];

function main() {
  assert.ok(docChange, 'app.js 必须监听 change 事件');

  // 1. 筛选条里的 select 改了 -> 自动提交
  const form = makeFilterForm();
  form.hasAutoSubmit = true;
  const select = makeSelect(form);
  docChange(changeEvent(select));
  assert.strictEqual(form.submitted, 1, '筛选条里的下拉框改了应自动提交');

  // 2. 没有 data-auto-submit 的表单里的 select 改了 -> 不自动提交
  const otherForm = makeFilterForm();
  otherForm.hasAutoSubmit = false;
  const otherSelect = makeSelect(otherForm);
  docChange(changeEvent(otherSelect));
  assert.strictEqual(otherForm.submitted, 0, '普通表单里的下拉框不该被自动提交');

  // 3. 输入框（价格上下限）改了 -> 不自动提交（得等用户点「筛选」）
  const inputForm = makeFilterForm();
  inputForm.hasAutoSubmit = true;
  const input = makeSelect(inputForm, 'INPUT');
  docChange(changeEvent(input));
  assert.strictEqual(inputForm.submitted, 0, '输入框不该自动提交（否则每敲一个字就跳一次）');

  console.log('ok - 筛选条里的下拉框一改就自动提交');
}

main();
