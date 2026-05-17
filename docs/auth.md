# 灵犀助手认证与资料接口

## 认证接口

- `GET /api/auth/status`
  - 说明：校验当前 Token 状态
  - 参数：`auth_token`

- `POST /api/auth/guest`
  - 说明：游客模式进入
  - 参数：`guest_session_id`

- `POST /api/auth/request-code`
  - 说明：发送注册或找回密码验证码
  - 参数：`phone`、`purpose=register|reset`

- `POST /api/auth/register`
  - 说明：注册并签发 JWT
  - 参数：`name`、`nickname`、`age`、`visual_impairment_type`、`visual_impairment_custom`、`gender`、`phone`、`sms_code`、`password`、`id_card`、`email`

- `POST /api/auth/login`
  - 说明：手机号密码登录
  - 参数：`phone`、`password`

- `POST /api/auth/password/reset`
  - 说明：验证码找回密码
  - 参数：`phone`、`sms_code`、`new_password`

- `POST /api/auth/logout`
  - 说明：退出登录并吊销当前会话
  - 参数：`auth_token`

## 资料接口

- `GET /api/profile`
  - 说明：读取当前用户资料
  - 参数：`auth_token`

- `POST /api/profile`
  - 说明：更新昵称、邮箱、手机号、头像地址
  - 参数：`auth_token`、`nickname`、`email`、`phone`、`avatar_url`

## 隐私接口

- `GET /api/privacy/export`
  - 说明：导出当前账号资料
  - 参数：`auth_token`

- `POST /api/privacy/delete`
  - 说明：删除当前账号
  - 参数：`auth_token`、`password`、`confirmation=DELETE`

## 前端交互

- 首页顶部提供三选一入口：`游客模式`、`手机号登录`、`注册账号`
- 登录成功后右上角显示头像菜单
- 头像菜单支持：
  - `修改资料`：跳转 `/profile`
  - `退出登录`：调用 `/api/auth/logout`
- `/profile` 页面支持修改：
  - 昵称
  - 邮箱
  - 手机号
  - 头像 CDN 地址
