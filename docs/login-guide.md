# 可视化登录指南

通过 Chrome DevTools Protocol (CDP)，你可以在宿主机上直接操作容器内的 Chromium 浏览器，手动登录目标网站。

## 第一步：启动服务

```bash
docker compose -p job-hunter up -d
```

## 第二步：连接远程浏览器

1. 打开你的 **Chrome 浏览器**
2. 地址栏输入：`chrome://inspect`
3. 点击 **Configure...** 按钮
4. 在弹出的框中输入：`localhost:9222`
5. 点击 **Done**

此时你应该能看到一个 Remote Target 出现。

## 第三步：打开远程浏览器

点击 Remote Target 下的 **inspect** 链接。
这会弹出一个新的 DevTools 窗口。

## 第四步：登录网站

在 DevTools 窗口的地址栏输入你要登录的网站地址，例如：

```
https://www.liepin.com
```

然后正常使用你的账号登录。

## 第五步：验证

登录后，测试登录态是否已生效：

```bash
curl -X POST http://localhost:8850/crawl/url \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://www.liepin.com/"}'
```

如果返回的是登录后的页面内容（不是登录页），说明登录成功。

## 保持登录态

登录态保存在 `./chrome-profile/` 目录中：
- **容器重启**：登录态保留，无需重新登录
- **容器重建**（`docker compose build`）：profile 会重置，需要重新登录
- **登录过期**：重新执行上述步骤即可

## 常见问题

**Q: 看不到 Remote Target？**
A: 确认容器在运行：`docker compose ps`。检查端口映射：`curl http://localhost:9222/json/version`

**Q: 页面空白或加载失败？**
A: 容器内的 Chromium 运行在无头模式（headless），部分功能受限，但正常浏览网站没有问题。
