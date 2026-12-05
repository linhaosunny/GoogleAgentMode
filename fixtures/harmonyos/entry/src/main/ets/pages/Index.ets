@Entry
@Component
struct Index {
  @State message: string = 'Hello GamFixture';

  build() {
    RelativeContainer() {
      Text(this.message)
        .fontSize(50)
        .fontWeight(FontWeight.Bold)
        .textAlign(TextAlign.Center)
    }
    .height('100%')
    .width('100%')
  }
}
