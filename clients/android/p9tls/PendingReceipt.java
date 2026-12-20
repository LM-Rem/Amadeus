package org.amadeus.p9tls;

/** The only persisted editor state. Never serialize a request or its date. */
final class PendingReceipt {
    private static final String EPOCH = "[0-9a-f]{32}";
    private static final String EVENT = "[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}";

    static String encode(String epoch, int sequence, String event) {
        if (!epoch.matches(EPOCH) || sequence < 1 || sequence > 2000 || !event.matches(EVENT))
            throw new IllegalArgumentException();
        return epoch + "/" + sequence + "/" + event;
    }

    static int target(String token, String epoch) {
        if (token == null) return 0;
        String[] fields = token.split("/", -1);
        if (fields.length != 3 || !fields[0].matches(EPOCH) || !fields[1].matches("[1-9][0-9]{0,3}")
                || Integer.parseInt(fields[1]) > 2000 || !fields[2].matches(EVENT))
            throw new IllegalArgumentException();
        return epoch.equals(fields[0]) ? Integer.parseInt(fields[1]) : -1;
    }

    static String check(String token, String epoch, int sequence, String last, boolean retired) {
        return check(token, epoch, sequence, last, retired, null);
    }

    static String check(String token, String epoch, int sequence, String last, boolean retired, String historical) {
        int target;
        try {
            target = target(token, epoch);
        } catch (IllegalArgumentException e) {
            return "核对记录异常，无法判定";
        }
        if (target == 0) return "";
        if (target < 0) return "账本不同，请重连原服务核对";
        if (retired) return "预约已撤回，请同步核对";
        String event = token.substring(token.lastIndexOf('/') + 1);
        if (sequence > target && event.equals(historical) && !event.equals(last))
            return "上次改期已写入，之后还有新修订";
        if (sequence == target && event.equals(last))
            return "上次改期已写入，请同步查看当前日期";
        if (sequence == target - 1 && !event.equals(last))
            return "尚未查到上次改期，请同步核对";
        return "序号或事件不一致，无法判定上次结果";
    }
}
