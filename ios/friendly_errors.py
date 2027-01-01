def _make(title: str, detail: str, action: str) -> dict[str, str]:
    return {
        "title": title,
        "detail": detail,
        "action": action,
    }


def explain_error(kind: str, stage: str) -> dict[str, str]:
    k = kind.strip().lower() if isinstance(kind, str) else ""
    s = stage.strip().lower() if isinstance(stage, str) else ""

    device_action = "请先解锁设备并点击信任此电脑，再检查数据线和驱动。"

    if k == "nodeviceconnectederror":
        return _make(
            "未检测到设备",
            "没有检测到可用的 iPhone 或 iPad。",
            device_action,
        )

    if k == "notpairederror":
        return _make(
            "设备尚未配对",
            "当前电脑尚未获得设备信任。",
            device_action,
        )

    if k == "passwordrequirederror":
        return _make(
            "设备需要解锁",
            "设备锁屏验证尚未结束，当前操作无法继续。",
            device_action,
        )

    if k == "timeouterror" and s in {"device", "drivers"}:
        return _make(
            "设备操作超时",
            "等待设备响应超时，当前操作尚未结束。",
            device_action,
        )

    if k in {"accessdeniederror", "permissionerror"}:
        title = "访问被拒绝" if k == "accessdeniederror" else "权限不足"
        return _make(
            title,
            "当前操作缺少所需的安装目录权限。",
            "请检查安装目录权限并保留当前错误代号。",
        )

    if k == "filenotfounderror":
        if s in {"device", "resources", "sign_game", "sidestore"}:
            return _make(
                "缺少本机文件",
                "向导在本机找不到这一步需要的文件，具体路径见下方错误信息。",
                "请确认安装目录完整：不要移动或删除 game-files 里的游戏包、资源包和 tools 里的工具，再重新检查。",
            )
        return _make(
            "缺少安装文件",
            "安装或签名所需的文件没有找到。",
            "请重新完整解压原始安装包，并保留当前错误代号。",
        )

    if k == "appnotinstallederror":
        return _make(
            "手机上还没有这个游戏",
            "设备报告这个应用标识对应的游戏尚未装好，或系统还没有建立它的文件目录。",
            "请确认 iLoader 已显示安装成功；在手机上打开游戏一次并划掉，回到向导点「重新检测设备」再试。",
        )

    if k in {"afcfilenotfounderror", "afcexception"}:
        return _make(
            "手机上的文件读取失败",
            "向导在游戏的文件目录里找不到需要的文件，或这个目录还没建立。",
            "请保持手机解锁并信任电脑；确认游戏已安装、至少打开过一次，再重试当前步骤。",
        )

    if k == "cancelled":
        return _make(
            "操作已取消",
            "操作尚未完成，当前结果不可用。",
            "请保留旧游戏和现有备份，确认后再继续。",
        )

    network_kinds = {
        "connecttimeout",
        "readtimeout",
        "connectionerror",
        "proxyerror",
        "sslerror",
        "timeouterror",
    }

    if k in network_kinds:
        if k == "connecttimeout":
            net_title = "连接超时"
        elif k == "readtimeout":
            net_title = "读取数据超时"
        elif k == "connectionerror":
            net_title = "网络连接失败"
        elif k == "proxyerror":
            net_title = "代理连接异常"
        elif k == "sslerror":
            net_title = "证书验证失败"
        else:
            net_title = "操作超时"

        if s == "files":
            if k == "sslerror":
                return _make(
                    net_title,
                    "下载安装包时证书验证未通过，无法确认文件完整。",
                    "请改用完整包并在本机选择本地校验；同时检查系统时间和证书有效性。",
                )
            return _make(
                net_title,
                "下载安装包时网络未正常响应，无法确认文件完整。",
                "请改用完整包并在本机选择本地校验。",
            )

        if s in {"sign_game", "sidestore", "renewal"}:
            if k == "sslerror":
                return _make(
                    net_title,
                    "连接 Apple 签名服务时证书验证未通过。",
                    "Apple 签名服务仍需正常网络；请检查系统时间和证书有效性，确认可信后手动重试。",
                )
            return _make(
                net_title,
                "连接 Apple 签名服务时网络未正常响应。",
                "Apple 签名服务仍需正常网络，请保持连接后手动重试。",
            )

        if k == "sslerror":
            return _make(
                net_title,
                "证书验证未通过，网络请求尚未结束。",
                "请检查系统时间和证书有效性，确认可信后再手动重试，并保留当前错误代号。",
            )

        if k == "proxyerror":
            return _make(
                net_title,
                "代理连接未正常响应，网络请求尚未结束。",
                "请检查代理设置和网络连接后手动重试，并保留当前错误代号。",
            )

        return _make(
            net_title,
            "网络请求未正常结束，当前操作尚未完成。",
            "请检查网络连接后手动重试，并保留当前错误代号。",
        )

    if k == "runtimeerror":
        return _make(
            "运行过程出错",
            "操作遇到未预期的运行错误。",
            "请保留当前错误代号并反馈给支持人员，在确认前保持现有状态。",
        )

    return _make(
        "未识别的错误",
        "当前异常类型无法安全归类。",
        "请保留当前错误代号并反馈给支持人员，在确认前保持现有状态。",
    )
