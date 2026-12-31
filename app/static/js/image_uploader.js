/* 内容图片上传控件（发布页与编辑页共用）。
 *
 * 之前这段逻辑在 services/goods/tasks 三个 publish.html 里各抄了一份，
 * 改一处要改三处（这次就漏了：编辑页要显示已有图片，三份都得改）。
 * 抽到这里，target_type 由宏写进 data-target-type。
 *
 * 已有图片（编辑页里之前传的那几张）由模板直接渲染在 [data-image-list] 里，
 * 它们的删除按钮带 data-bound="1"：点掉只从表单里去掉，提交时由服务端统一删——
 * 删除接口只管"已上传但还没绑到内容"的图片（target_id = 0）。
 */
(function () {
  'use strict';

  var box = document.querySelector('[data-image-uploader]');
  if (!box) return;

  var input = box.querySelector('[data-image-input]');
  var list = box.querySelector('[data-image-list]');
  var hidden = box.querySelector('[data-image-ids]');
  var counter = box.querySelector('[data-image-count]');
  var max = parseInt(box.getAttribute('data-max'), 10) || 5;
  var targetType = box.getAttribute('data-target-type') || '';

  function ids() {
    return (hidden.value || '').split(',').filter(function (v) { return v; });
  }

  function saveIds(next) {
    hidden.value = next.join(',');
    counter.textContent = '已选 ' + next.length + ' / ' + max + ' 张';
  }

  function removePreview(button) {
    var node = button.closest('div');
    if (node) node.remove();
  }

  function addPreview(item) {
    var wrap = document.createElement('div');
    wrap.className = 'position-relative border rounded';
    wrap.style.width = '96px';
    wrap.style.height = '96px';
    wrap.innerHTML =
      '<img src="' + item.thumbnail_url + '" alt="图片" ' +
      'style="width:96px;height:96px;object-fit:cover;" class="rounded">' +
      '<button type="button" class="btn btn-sm btn-danger position-absolute top-0 end-0 m-1" ' +
      'data-remove="' + item.id + '" style="padding:0 6px;line-height:1.2;">×</button>';
    list.appendChild(wrap);
  }

  input.addEventListener('change', function () {
    var file = input.files && input.files[0];
    if (!file) return;
    if (ids().length >= max) {
      showToast('最多上传 ' + max + ' 张图片', 'warning');
      input.value = '';
      return;
    }
    var form = new FormData();
    form.append('file', file);
    form.append('target_type', targetType);
    apiRequest('/api/uploads/images', { method: 'POST', body: form })
      .then(function (data) {
        addPreview(data);
        saveIds(ids().concat([data.id]));
        input.value = '';
      })
      .catch(function (err) {
        showToast(err.message, 'danger');
        input.value = '';
      });
  });

  list.addEventListener('click', function (event) {
    var button = event.target.closest('[data-remove]');
    if (!button) return;
    var imageId = button.getAttribute('data-remove');

    // 已经绑在内容上的图片：不能走删除接口（它只删未绑定的），
    // 先从表单里去掉，提交时服务端按这份名单把去掉的删掉。
    if (button.getAttribute('data-bound') === '1') {
      saveIds(ids().filter(function (v) { return String(v) !== String(imageId); }));
      removePreview(button);
      return;
    }

    apiRequest('/api/uploads/images/' + imageId, { method: 'DELETE' })
      .then(function () {
        saveIds(ids().filter(function (v) { return String(v) !== String(imageId); }));
        removePreview(button);
      })
      .catch(function (err) { showToast(err.message, 'danger'); });
  });

  saveIds(ids());
})();
