/* 前端脚本行为测试：图片上传控件的删除按钮分两种。
 *
 *   * 已绑在内容上的图片（编辑页里之前传的那几张，按钮带 data-bound="1"）：
 *     点 × 只把它从表单的 image_ids 里去掉，**不调删除接口**——
 *     删除接口只管"已上传但还没绑到内容"的图片（target_id = 0），
 *     已经绑在内容上的图走接口会被拒（"该图片已绑定到内容"），
 *     真正删除由服务端在提交时按表单里的名单同步。
 *   * 刚上传还没提交的图片：点 × 要调接口把文件释放掉。
 *
 * 跑法：node tests/js/image_uploader.test.js
 * （pytest 里由 tests/test_content_images.py 调用；没有 node 时那条用例会跳过）
 */

'use strict';

const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const UPLOADER_JS =
  process.env.IMAGE_UPLOADER_JS ||
  path.join(__dirname, '..', '..', 'app', 'static', 'js', 'image_uploader.js');

// ---- 最小 DOM 桩 ----
function makeTarget(tagName) {
  return {
    tagName: tagName || 'DIV',
    _listeners: {},
    parent: null,
    attributes: {},
    children: [],
    style: {},
    dataset: {},
    value: '',
    textContent: '',
    innerHTML: '',
    files: null,
    addEventListener(type, fn) {
      (this._listeners[type] = this._listeners[type] || []).push(fn);
    },
    dispatch(event) {
      if (!event.target) event.target = this;
      (this._listeners[event.type] || []).forEach((fn) => fn(event));
    },
    getAttribute(name) {
      return this.attributes[name] === undefined ? null : this.attributes[name];
    },
    setAttribute(name, value) {
      this.attributes[name] = value;
    },
    appendChild(child) {
      this.children.push(child);
      return child;
    },
    remove() {
      if (this.parent) {
        this.parent.children = this.parent.children.filter((c) => c !== this);
      }
    },
    closest() {
      return null;
    },
    querySelector() {
      return null;
    }
  };
}

const documentStub = makeTarget('DOCUMENT');
documentStub.querySelector = function (selector) {
  return selector === '[data-image-uploader]' ? uploaderBox : null;
};
documentStub.getElementById = function () { return null; };

globalThis.window = globalThis;
globalThis.document = documentStub;

// ---- apiRequest / showToast 打桩 ----
const apiCalls = [];
globalThis.apiRequest = function (url) {
  apiCalls.push(url);
  return Promise.resolve({});
};
globalThis.showToast = function () {};

// ---- 造一个图片上传控件 ----
const uploaderBox = makeTarget('DIV');
uploaderBox.attributes['data-max'] = '5';
uploaderBox.attributes['data-target-type'] = 'service';

const input = makeTarget('INPUT');
const list = makeTarget('DIV');
const hidden = makeTarget('INPUT');
hidden.value = '';
const counter = makeTarget('SPAN');

uploaderBox.querySelector = function (selector) {
  if (selector === '[data-image-input]') return input;
  if (selector === '[data-image-list]') return list;
  if (selector === '[data-image-ids]') return hidden;
  if (selector === '[data-image-count]') return counter;
  return null;
};

vm.runInThisContext(fs.readFileSync(UPLOADER_JS, 'utf8'), { filename: UPLOADER_JS });

function makeRemoveButton(imageId, bound) {
  const button = makeTarget('BUTTON');
  button.attributes['data-remove'] = String(imageId);
  if (bound) button.attributes['data-bound'] = '1';
  const wrap = makeTarget('DIV');
  wrap.children = [button];
  button.parent = wrap;
  wrap.parent = list;
  list.children.push(wrap);
  button.closest = function (selector) {
    if (selector === '[data-remove]') return button;
    if (selector === 'div') return wrap;
    return null;
  };
  return { button: button, wrap: wrap };
}

function click(button) {
  const event = {
    type: 'click',
    target: { closest: function (selector) {
      return selector === '[data-remove]' ? button : null;
    } }
  };
  list.dispatch(event);
}

async function main() {
  // 1. 已绑在内容上的图片：点 × 只从表单里去掉，不调接口
  hidden.value = '11,12';
  const bound = makeRemoveButton(11, true);
  click(bound.button);

  assert.strictEqual(hidden.value, '12', '点 × 后应从 image_ids 里去掉这张');
  assert.strictEqual(apiCalls.length, 0, '已绑定的图片不该调删除接口');
  assert.strictEqual(list.children.length, 0, '预览应该被移除');

  // 2. 刚上传、还没绑定的图片：点 × 要调接口
  hidden.value = '21';
  const fresh = makeRemoveButton(21, false);
  click(fresh.button);

  assert.strictEqual(apiCalls.length, 1, '未绑定的图片点 × 应该调删除接口');
  assert.ok(apiCalls[0].indexOf('/api/uploads/images/21') !== -1, '调错了接口：' + apiCalls[0]);
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.strictEqual(hidden.value, '', '删除成功后应从 image_ids 里去掉');
  assert.strictEqual(list.children.length, 0, '预览应该被移除');

  console.log('ok - 图片删除按钮分"已绑定"和"未绑定"两种处理');
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
