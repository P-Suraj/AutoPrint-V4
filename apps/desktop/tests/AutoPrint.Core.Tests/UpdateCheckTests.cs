using System.Net;
using System.Net.Http;
using AutoPrint.Core;
using Xunit;

namespace AutoPrint.Core.Tests;

/// <summary>The "new version ready" message: shown only for a real, newer release; a failed or odd answer shows nothing.</summary>
public class UpdateCheckTests
{
    [Theory]
    [InlineData("4.0.9", "v4.1.0", "4.1.0")]
    [InlineData("4.0.9", "4.0.10", "4.0.10")]          // compared as numbers, not text
    [InlineData("4.1.0", "v4.1.0", null)]               // same version
    [InlineData("4.1.0", "v4.0.9", null)]               // older release
    [InlineData("4.1.0", "v4.2.0-beta", null)]          // not a plain release number
    [InlineData("4.1.0", "", null)]
    [InlineData("4.1.0", null, null)]
    [InlineData("dev", "v9.9.9", null)]                 // a home-made build never nags
    public void Newer_only_for_a_higher_plain_release(string running, string? tag, string? expected) =>
        Assert.Equal(expected, UpdateCheck.NewerThan(running, tag));

    private sealed class Answer(HttpStatusCode code, string body) : HttpMessageHandler
    {
        public HttpRequestMessage? Seen;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            Seen = request;
            return Task.FromResult(new HttpResponseMessage(code) { Content = new StringContent(body) });
        }
    }

    [Fact]
    public async Task Reads_the_tag_from_GitHub_with_a_user_agent()
    {
        var h = new Answer(HttpStatusCode.OK, """{"tag_name":"v4.1.0","name":"AutoPrint 4.1.0"}""");
        Assert.Equal("v4.1.0", await UpdateCheck.LatestTagAsync(new HttpClient(h), CancellationToken.None));
        Assert.Equal(UpdateCheck.LatestReleaseApi, h.Seen!.RequestUri!.ToString());
        Assert.Contains("AutoPrint-ShopApp", h.Seen.Headers.UserAgent.ToString());
    }

    [Theory]
    [InlineData(HttpStatusCode.NotFound, """{"message":"Not Found"}""")]          // no release yet
    [InlineData(HttpStatusCode.Forbidden, """{"message":"rate limit"}""")]
    [InlineData(HttpStatusCode.OK, "<html>captive portal</html>")]                // shop Wi-Fi login page
    [InlineData(HttpStatusCode.OK, """{"tag_name":42}""")]
    public async Task A_bad_answer_means_no_message(HttpStatusCode code, string body) =>
        Assert.Null(await UpdateCheck.LatestTagAsync(new HttpClient(new Answer(code, body)), CancellationToken.None));
}
