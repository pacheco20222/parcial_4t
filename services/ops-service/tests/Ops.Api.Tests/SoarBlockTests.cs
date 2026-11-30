using System.Net;
using System.Reflection;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Ops.Api.Auth;
using StackExchange.Redis;

namespace Ops.Api.Tests;

public class SoarBlockTests
{
    [Theory]
    [InlineData(true, false, 403)]
    [InlineData(false, false, 204)]
    [InlineData(false, true, 204)]
    public async Task RedisContainmentBlocksOrFailsOpen(bool blocked, bool failed, int expected)
    {
        var database = DispatchProxy.Create<IDatabase, RedisFake>();
        var databaseFake = (RedisFake)(object)database;
        databaseFake.Handler = (method, arguments) =>
        {
            Assert.Equal("KeyExistsAsync", method.Name);
            Assert.Equal("soar:block:ip:198.51.100.7", arguments![0]!.ToString());
            return failed ? Task.FromException<bool>(new RedisConnectionException(ConnectionFailureType.UnableToConnect, CommandFlags.None, "Offline"))
                : Task.FromResult(blocked);
        };
        var connection = DispatchProxy.Create<IConnectionMultiplexer, RedisFake>();
        ((RedisFake)(object)connection).Handler = (_, _) => database;
        using var services = new ServiceCollection().AddLogging().AddProblemDetails()
            .AddSingleton(connection).BuildServiceProvider();
        var context = Context(services, "/auth/login");
        await Middleware().InvokeAsync(context, services.GetRequiredService<ILogger<SoarBlockMiddleware>>());
        Assert.Equal(expected, context.Response.StatusCode);
        Assert.Equal(1, databaseFake.Calls);
    }

    [Theory]
    [InlineData("/healthz", true)]
    [InlineData("/readyz", true)]
    [InlineData("/auth/login", false)]
    public async Task HealthChecksAndMissingRedisContinue(string path, bool registerRedis)
    {
        var connection = DispatchProxy.Create<IConnectionMultiplexer, RedisFake>();
        var fake = (RedisFake)(object)connection;
        var collection = new ServiceCollection().AddLogging();
        if (registerRedis) collection.AddSingleton(connection);
        using var services = collection.BuildServiceProvider();
        var context = Context(services, path);
        await Middleware().InvokeAsync(context, services.GetRequiredService<ILogger<SoarBlockMiddleware>>());
        Assert.Equal(204, context.Response.StatusCode);
        Assert.Equal(0, fake.Calls);
    }

    private static SoarBlockMiddleware Middleware() => new(context =>
    {
        context.Response.StatusCode = 204; return Task.CompletedTask;
    });

    private static DefaultHttpContext Context(IServiceProvider services, string path)
    {
        var context = new DefaultHttpContext { RequestServices = services };
        context.Connection.RemoteIpAddress = IPAddress.Parse("::ffff:198.51.100.7");
        context.Request.Path = path;
        context.Response.Body = new MemoryStream();
        return context;
    }

    public class RedisFake : DispatchProxy
    {
        public Func<MethodInfo, object?[]?, object?> Handler { get; set; } = (_, _) => null;
        public int Calls { get; private set; }

        protected override object? Invoke(MethodInfo? targetMethod, object?[]? args)
        {
            if (targetMethod!.Name == "Dispose") return null;
            Calls++;
            return Handler(targetMethod, args);
        }
    }
}
