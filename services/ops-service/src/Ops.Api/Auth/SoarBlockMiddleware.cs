using StackExchange.Redis;

namespace Ops.Api.Auth;

public sealed class SoarBlockMiddleware(RequestDelegate next)
{
    public async Task InvokeAsync(HttpContext context, ILogger<SoarBlockMiddleware> log)
    {
        var address = context.Connection.RemoteIpAddress;
        if (context.Request.Path == "/healthz" || context.Request.Path == "/readyz" || address is null)
        {
            await next(context); return;
        }
        var redis = context.RequestServices.GetService<IConnectionMultiplexer>();
        var blocked = false;
        if (redis is not null)
        {
            if (address.IsIPv4MappedToIPv6) address = address.MapToIPv4();
            try { blocked = await redis.GetDatabase().KeyExistsAsync($"soar:block:ip:{address}"); }
            catch (RedisException)
            {
                // Dashboard availability takes priority over containment during a Redis outage.
                SecurityLog.Event(log, "soar.check_failed", context);
            }
        }
        if (blocked)
        {
            SecurityLog.Event(log, "soar.request_blocked", context);
            await Results.Problem(statusCode: 403, title: "Forbidden.").ExecuteAsync(context); return;
        }
        await next(context);
    }
}
